"""Test script to verify tool call accumulation works correctly."""

import pytest
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall, ChoiceDeltaToolCallFunction

from quickapp.common.chat_completion_stream.stream_result import ChatStreamAccumulator
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall


def test_tool_call_accumulation():
    """Test that tool calls are accumulated correctly from deltas."""
    result = ChatStreamAccumulator()

    # Simulate the streaming deltas shown in the logs
    delta1 = ChoiceDeltaToolCall(
        index=0,
        id='chatcmpl-tool-a89453224f0a3994',
        function=ChoiceDeltaToolCallFunction(arguments=None, name='geo_code_de9a'),
        type='function',
    )

    delta2 = ChoiceDeltaToolCall(
        index=0,
        id=None,
        function=ChoiceDeltaToolCallFunction(arguments='{"q": "', name=None),
        type=None,
    )

    delta3 = ChoiceDeltaToolCall(
        index=0, id=None, function=ChoiceDeltaToolCallFunction(arguments='NY', name=None), type=None
    )

    delta4 = ChoiceDeltaToolCall(
        index=0, id=None, function=ChoiceDeltaToolCallFunction(arguments='"}', name=None), type=None
    )

    # Apply all deltas
    result.append_tool_call_delta(delta1)
    result.append_tool_call_delta(delta2)
    result.append_tool_call_delta(delta3)
    result.append_tool_call_delta(delta4)

    # Verify accumulated tool calls
    tool_calls = result.tool_calls
    assert tool_calls is not None
    assert len(tool_calls) == 1

    tc = tool_calls[0]
    assert tc.id == 'chatcmpl-tool-a89453224f0a3994'
    assert tc.name == 'geo_code_de9a'
    assert tc.arguments == '{"q": "NY"}'


def test_multiple_tool_calls_accumulation():
    """Test accumulation of multiple parallel tool calls."""
    result = ChatStreamAccumulator()

    # First tool call - delta with id
    result.append_tool_call_delta(
        ChoiceDeltaToolCall(
            index=0,
            id='call-1',
            function=ChoiceDeltaToolCallFunction(arguments=None, name='tool_a'),
            type='function',
        )
    )
    # Second tool call - delta with id
    result.append_tool_call_delta(
        ChoiceDeltaToolCall(
            index=1,
            id='call-2',
            function=ChoiceDeltaToolCallFunction(arguments=None, name='tool_b'),
            type='function',
        )
    )
    # Arguments for the first tool call
    result.append_tool_call_delta(
        ChoiceDeltaToolCall(
            index=0,
            id=None,
            function=ChoiceDeltaToolCallFunction(arguments='{"x": 1}', name=None),
            type=None,
        )
    )
    # Arguments for the second tool call
    result.append_tool_call_delta(
        ChoiceDeltaToolCall(
            index=1,
            id=None,
            function=ChoiceDeltaToolCallFunction(arguments='{"y": 2}', name=None),
            type=None,
        )
    )

    tool_calls = result.tool_calls
    assert tool_calls is not None
    assert len(tool_calls) == 2

    assert tool_calls[0].id == 'call-1'
    assert tool_calls[0].name == 'tool_a'
    assert tool_calls[0].arguments == '{"x": 1}'

    assert tool_calls[1].id == 'call-2'
    assert tool_calls[1].name == 'tool_b'
    assert tool_calls[1].arguments == '{"y": 2}'


def test_no_tool_calls_returns_none():
    """Test that tool_calls returns None when no deltas have been appended."""
    result = ChatStreamAccumulator()
    assert result.tool_calls is None


def test_accessing_id_before_set_raises():
    """Test that accessing id before it has been accumulated raises ValueError."""
    tc = AccumulatedToolCall()
    with pytest.raises(ValueError, match="id has not been received"):
        _ = tc.id


def test_accessing_name_before_set_raises():
    """Test that accessing a name before it has been accumulated raises ValueError."""
    tc = AccumulatedToolCall()
    with pytest.raises(ValueError, match="name has not been received"):
        _ = tc.name


def test_accessing_arguments_before_set_returns_empty_object():
    """If a tool call never streams any arguments chunks, arguments should default to '{}' ."""
    tc = AccumulatedToolCall()
    assert tc.arguments == "{}"


def test_tool_call_without_arguments_is_accumulated_from_deltas():
    """Simulate streaming deltas where id/name arrive but arguments never do."""
    result = ChatStreamAccumulator()

    # First (and only) delta for the tool call: id + name present, arguments absent.
    result.append_tool_call_delta(
        ChoiceDeltaToolCall(
            index=0,
            id="call-no-args",
            function=ChoiceDeltaToolCallFunction(arguments=None, name="tool_without_args"),
            type="function",
        )
    )

    tool_calls = result.tool_calls
    assert tool_calls is not None
    assert len(tool_calls) == 1

    tc = tool_calls[0]
    assert tc.id == "call-no-args"
    assert tc.name == "tool_without_args"
    assert tc.arguments == "{}"


def test_arguments_accumulated_across_deltas():
    """Test that arguments are correctly concatenated across multiple deltas."""
    tc = AccumulatedToolCall()
    tc.append_delta(
        ChoiceDeltaToolCall(
            index=0,
            id="c1",
            function=ChoiceDeltaToolCallFunction(arguments=None, name="f"),
            type="function",
        )
    )

    # No arguments chunks yet => default empty object.
    assert tc.arguments == "{}"

    tc.append_delta(
        ChoiceDeltaToolCall(
            index=0,
            id=None,
            function=ChoiceDeltaToolCallFunction(arguments='{"a":', name=None),
            type=None,
        )
    )
    assert tc.arguments == '{"a":'

    tc.append_delta(
        ChoiceDeltaToolCall(
            index=0,
            id=None,
            function=ChoiceDeltaToolCallFunction(arguments=" 1}", name=None),
            type=None,
        )
    )
    assert tc.arguments == '{"a": 1}'


def test_of_builds_a_complete_tool_call():
    tool_call = AccumulatedToolCall.of("call-1", "my_tool", '{"a": 1}')

    assert tool_call.id == "call-1"
    assert tool_call.name == "my_tool"
    assert tool_call.arguments == '{"a": 1}'
    sdk_call = tool_call.to_sdk_tool_call()
    assert sdk_call.id == "call-1"
    assert sdk_call.function.name == "my_tool"


def test_empty_arguments_default_to_an_empty_object():
    assert AccumulatedToolCall.of("call-1", "my_tool", "").arguments == "{}"


@pytest.mark.parametrize(
    "arguments, expected",
    [('{"a": 1}', '{"a": 1}'), ('{"a": 1', "{}"), ("[]", "{}"), ("null", "{}")],
)
def test_sdk_tool_call_never_carries_malformed_arguments(arguments, expected):
    sdk_call = AccumulatedToolCall.of("call-1", "my_tool", arguments).to_sdk_tool_call()

    assert sdk_call.function.arguments == expected
