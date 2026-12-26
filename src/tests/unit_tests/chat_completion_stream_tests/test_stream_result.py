"""Tests for ``quickapp.common.chat_completion_stream.stream_result``."""

from unittest.mock import MagicMock

from aidial_sdk.chat_completion import Attachment
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall, ChoiceDeltaToolCallFunction

from quickapp.common.chat_completion_stream.models import ChunkUsageFootprint
from quickapp.common.chat_completion_stream.stream_result import (
    ChatStreamAccumulator,
    Usage,
    ensure_attachment_url_or_data,
)
from quickapp.common.chat_completion_stream.tool_call import AccumulatedToolCall
from quickapp.common.deployment_usage import ModelUsage


def test_apply_usage_footprint_raw_usage_none_uses_token_pair():
    acc = ChatStreamAccumulator()
    acc.apply_usage_footprint(ChunkUsageFootprint(prompt_tokens=10, completion_tokens=20))
    assert acc.usage is not None
    assert acc.usage.prompt_tokens == 10
    assert acc.usage.completion_tokens == 20


def test_apply_usage_footprint_incomplete_tokens_leaves_usage_unchanged():
    acc = ChatStreamAccumulator()
    acc.set_usage(Usage(1, 1))
    acc.apply_usage_footprint(ChunkUsageFootprint(prompt_tokens=5, completion_tokens=None))
    assert acc.usage.prompt_tokens == 1
    assert acc.usage.completion_tokens == 1


def test_merge_state_and_property_empty():
    acc = ChatStreamAccumulator()
    assert acc.state is None
    acc.merge_state({})
    assert acc.state is None
    acc.merge_state({"a": 1})
    assert acc.state == {"a": 1}
    acc.merge_state({"b": 2})
    assert acc.state == {"a": 1, "b": 2}


def test_append_stage_delta_accumulates_by_index():
    acc = ChatStreamAccumulator()
    acc.append_stage_delta({"name": "A", "content": "x"}, position=0)
    acc.append_stage_delta({"content": "yz"}, position=0)
    stages = acc.stages
    assert len(stages) == 1
    assert stages[0]["name"] == "A"
    assert stages[0]["content_length"] == 3
    assert "content" not in stages[0]


def test_attachments_or_none():
    acc = ChatStreamAccumulator()
    assert acc.attachments_or_none is None
    att = Attachment(type="text/plain", title="t", data="aGk=")
    acc.append_attachment(att)
    assert acc.attachments_or_none == [att]


def test_fix_sdk_attachment_sets_data_when_no_url_no_reference():
    att = MagicMock()
    att.data = None
    att.url = None
    att.reference_url = None
    ensure_attachment_url_or_data(att)
    assert att.data == ""


def test_fix_sdk_attachment_copies_reference_url_to_url():
    att = MagicMock()
    att.data = None
    att.url = None
    att.reference_url = "files/ref"
    ensure_attachment_url_or_data(att)
    assert att.url == "files/ref"


def test_extend_annotations_accumulates_in_order():
    acc = ChatStreamAccumulator()
    acc.extend_annotations([{"id": "a"}])
    acc.extend_annotations([{"id": "b"}])
    assert acc.annotations == [{"id": "a"}, {"id": "b"}]


def test_apply_usage_footprint_collects_usage_per_model():
    accumulator = ChatStreamAccumulator()
    accumulator.apply_usage_footprint(
        ChunkUsageFootprint(
            per_model=(ModelUsage(model="a", prompt_tokens=1, completion_tokens=2),)
        )
    )
    accumulator.apply_usage_footprint(
        ChunkUsageFootprint(
            per_model=(ModelUsage(model="b", prompt_tokens=3, completion_tokens=4),)
        )
    )

    assert [m.model for m in accumulator.usage_per_model] == ["a", "b"]
    assert accumulator.usage is None


def test_form_schema_replace_semantics():
    acc = ChatStreamAccumulator()
    assert acc.form_schema is None

    acc.set_form_schema({"a": 1})
    assert acc.form_schema == {"a": 1}

    # last chunk wins
    acc.set_form_schema({"b": 2})
    assert acc.form_schema == {"b": 2}

    # empty dict clears the form
    acc.set_form_schema({})
    assert acc.form_schema == {}


def test_append_content_caches_until_next_append():
    acc = ChatStreamAccumulator()
    assert acc.content == ""
    acc.append_content("hello")
    acc.append_content(" ")
    first = acc.content
    assert first == "hello "
    assert acc.content is first
    acc.append_content("world")
    assert acc.content == "hello world"


def test_accumulated_tool_call_caches_and_appends_chunks():
    tc = AccumulatedToolCall()
    assert tc.arguments == "{}"
    assert tc.id_or_none is None

    tc.append_delta(
        ChoiceDeltaToolCall(
            index=0,
            id="call_1",
            function=ChoiceDeltaToolCallFunction(name="search", arguments='{"q": '),
        )
    )
    tc.append_delta(
        ChoiceDeltaToolCall(
            index=0,
            id=None,
            function=ChoiceDeltaToolCallFunction(name="", arguments='"dial"}'),
        )
    )
    assert tc.id == "call_1"
    assert tc.name == "search"
    args = tc.arguments
    assert args == '{"q": "dial"}'
    assert tc.arguments is args

    tc.append_delta(
        ChoiceDeltaToolCall(
            index=0,
            id=None,
            function=ChoiceDeltaToolCallFunction(name=None, arguments=" "),
        )
    )
    assert tc.arguments == '{"q": "dial"} '
