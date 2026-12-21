"""``form_source_tool_name_before`` — resolves the tool whose form the client is filling."""

from aidial_sdk.chat_completion import Message

from quickapp.common.form_utils import (
    form_source_tool_name_before,
    form_value_of,
    last_user_message_index,
)


def _assistant_with_call(tool_call_id: str, name: str) -> Message:
    return Message.model_validate(
        {
            "role": "assistant",
            "content": "calling",
            "tool_calls": [
                {
                    "id": tool_call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": "{}"},
                }
            ],
        }
    )


def _tool_with_schema(tool_call_id: str, schema=None) -> Message:
    return Message.model_validate(
        {
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": "result",
            "custom_content": {"form_schema": schema if schema is not None else {"type": "object"}},
        }
    )


def _user(content="hi") -> Message:
    return Message(role="user", content=content)


def test_no_form_in_history_returns_none():
    assert form_source_tool_name_before([_user()], 1) is None


def test_single_form_resolves_to_its_tool():
    msgs = [_user(), _assistant_with_call("tc-1", "tool_a"), _tool_with_schema("tc-1")]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_a"


def test_two_forms_in_same_turn_first_wins():
    """Orchestrator sends only the first form_schema of a turn (SDK: one per choice)."""
    msgs = [
        _user(),
        _assistant_with_call("tc-1", "tool_a"),
        _tool_with_schema("tc-1"),
        _assistant_with_call("tc-2", "tool_b"),
        _tool_with_schema("tc-2"),
    ]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_a"


def test_latest_turn_wins_across_turns():
    """A newer turn's form supersedes an older one."""
    msgs = [
        _user("first"),
        _assistant_with_call("tc-1", "tool_a"),
        _tool_with_schema("tc-1"),
        _user("second"),
        _assistant_with_call("tc-2", "tool_b"),
        _tool_with_schema("tc-2"),
    ]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_b"


def test_older_turn_used_when_latest_has_no_form():
    msgs = [
        _user("first"),
        _assistant_with_call("tc-1", "tool_a"),
        _tool_with_schema("tc-1"),
        _user("second"),
        _assistant_with_call("tc-2", "tool_b"),
        Message.model_validate({"role": "tool", "tool_call_id": "tc-2", "content": "no form here"}),
    ]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_a"


def test_index_limits_scan_to_prefix():
    msgs = [
        _user(),
        _assistant_with_call("tc-1", "tool_a"),
        _tool_with_schema("tc-1"),
        _user("after"),
    ]
    # index=3 excludes the trailing user message but includes the form
    assert form_source_tool_name_before(msgs, 3) == "tool_a"
    # index=1: only the first user message — no form yet
    assert form_source_tool_name_before(msgs, 1) is None


def test_empty_schema_dict_still_counts_as_form():
    msgs = [_user(), _assistant_with_call("tc-1", "tool_a"), _tool_with_schema("tc-1", schema={})]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_a"


def test_tool_only_history_shape():
    """Real history shape: assistant with tool_calls (no schema) + tool message with schema."""
    msgs = [
        _user(),
        _assistant_with_call("tc-1", "tool_a"),
        _tool_with_schema("tc-1"),
    ]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_a"


def test_latest_turn_wins_real_shape():
    msgs = [
        _user("one"),
        _assistant_with_call("tc-1", "tool_a"),
        _tool_with_schema("tc-1"),
        _user("two"),
        _assistant_with_call("tc-2", "tool_b"),
        _tool_with_schema("tc-2"),
    ]
    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_b"


class TestLastUserMessageIndex:
    def test_returns_last_user_message(self):
        msgs = [
            _user("a"),
            Message.model_validate(
                {"role": "user", "content": "b", "custom_content": {"form_value": {"x": 1}}}
            ),
            _user("c"),
        ]
        assert last_user_message_index(msgs) == 2

    def test_none_when_no_user_message(self):
        assert last_user_message_index([]) is None


def test_form_value_of():
    msg = Message.model_validate(
        {"role": "user", "content": "b", "custom_content": {"form_value": {"x": 1}}}
    )
    assert form_value_of(msg) == {"x": 1}
    assert form_value_of(_user()) is None


def test_proxied_call_resolves_to_the_wrapped_tool():
    proxied = Message.model_validate(
        {
            "role": "assistant",
            "content": "calling",
            "tool_calls": [
                {
                    "id": "tc-1",
                    "type": "function",
                    "function": {
                        "name": "internal_execute_deferred_tool",
                        "arguments": '{"name": "tool_a", "arguments": {"query": "q"}}',
                    },
                }
            ],
        }
    )
    msgs = [_user(), proxied, _tool_with_schema("tc-1")]

    assert form_source_tool_name_before(msgs, len(msgs)) == "tool_a"
