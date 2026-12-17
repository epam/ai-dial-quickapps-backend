import json

import pytest

from quickapp.common.proxy_tool_call import (
    effective_tool_call,
    parse_proxy_arguments,
    tool_call_log_label,
)
from quickapp.common.tool_names import INTERNAL_EXECUTE_DEFERRED_TOOL_NAME as PROXY


class TestParseProxyArguments:
    def test_object_arguments(self):
        assert parse_proxy_arguments('{"name": "t", "arguments": {"a": 1}}') == ("t", {"a": 1})

    def test_arguments_sent_as_a_json_string(self):
        assert parse_proxy_arguments('{"name": "t", "arguments": "{\\"a\\": 1}"}') == (
            "t",
            {"a": 1},
        )

    def test_missing_arguments_default_to_an_empty_object(self):
        assert parse_proxy_arguments('{"name": "t"}') == ("t", {})

    @pytest.mark.parametrize(
        "raw",
        [None, "", "not json", "[]", '{"arguments": {}}', '{"name": "", "arguments": {}}']
        + ['{"name": "t", "arguments": [1]}', '{"name": "t", "arguments": "nope"}'],
    )
    def test_malformed_is_none(self, raw):
        assert parse_proxy_arguments(raw) is None


class TestEffectiveToolCall:
    def test_proxy_call_is_replaced_by_the_wrapped_call(self):
        raw = json.dumps({"name": "real_tool", "arguments": {"session_id": "s1", "q": "x"}})

        name, arguments = effective_tool_call(PROXY, raw)

        assert name == "real_tool"
        assert json.loads(arguments) == {"session_id": "s1", "q": "x"}

    def test_other_calls_are_unchanged(self):
        assert effective_tool_call("real_tool", '{"a": 1}') == ("real_tool", '{"a": 1}')

    def test_malformed_proxy_call_is_unchanged(self):
        assert effective_tool_call(PROXY, "not json") == (PROXY, "not json")


class TestToolCallLogLabel:
    def test_proxy_call_shows_both_the_proxy_and_the_real_tool(self):
        raw = json.dumps({"name": "real_tool", "arguments": {"secret": "x"}})

        label = tool_call_log_label(PROXY, raw)

        assert label == f"{PROXY}:real_tool"
        assert "secret" not in label

    def test_direct_call_is_just_the_name(self):
        assert tool_call_log_label("real_tool", '{"a": 1}') == "real_tool"

    def test_malformed_proxy_call_is_just_the_proxy_name(self):
        assert tool_call_log_label(PROXY, "not json") == PROXY
