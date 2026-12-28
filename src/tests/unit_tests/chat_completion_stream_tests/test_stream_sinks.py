"""Unit tests for chat-stream DI sinks."""

from unittest.mock import MagicMock

from aidial_sdk.chat_completion import Attachment
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall, ChoiceDeltaToolCallFunction

from quickapp.common.chat_completion_stream.accumulation_stream_sink import AccumulationSink
from quickapp.common.chat_completion_stream.choice_ui_stream_sink import ChoiceUiSink
from quickapp.common.chat_completion_stream.models import (
    NormalizedChoiceDelta,
    NormalizedCustomContent,
)
from quickapp.common.chat_completion_stream.stage_wrapper_ui_stream_sink import StageWrapperUiSink
from quickapp.common.chat_completion_stream.stream_result import ChatStreamAccumulator
from quickapp.common.tool_names import INTERNAL_EXECUTE_DEFERRED_TOOL_NAME
from quickapp.tool_discovery._execute_deferred_tool import _ExecuteDeferredTool
from quickapp.tool_discovery._tool_configs import EXECUTE_DEFERRED_TOOL_CONFIG
from tests.unit_tests.stream_test_doubles import DummyStageWrapper, SpyChoice


def _tool_delta() -> NormalizedChoiceDelta:
    return NormalizedChoiceDelta(
        content=None,
        tool_calls=[
            ChoiceDeltaToolCall(
                index=0,
                id="call_1",
                type="function",
                function=ChoiceDeltaToolCallFunction(name="my_tool", arguments="{}"),
            )
        ],
    )


def test_accumulation_sink_always_records_content():
    acc = ChatStreamAccumulator()
    AccumulationSink(acc).on_delta(NormalizedChoiceDelta(content="hi", tool_calls=[]))
    assert acc.content == "hi"


def test_accumulation_sink_keeps_last_non_null_finish_reason():
    acc = ChatStreamAccumulator()
    sink = AccumulationSink(acc)
    sink.on_delta(NormalizedChoiceDelta(content="a", finish_reason="length"))
    sink.on_delta(NormalizedChoiceDelta(content="b"))
    assert acc.finish_reason == "length"


def test_choice_ui_sink_noop_without_destination():
    sink = ChoiceUiSink(ChatStreamAccumulator(), destination=None)
    sink.on_stream_start()
    sink.on_delta(NormalizedChoiceDelta(content="x", tool_calls=[]))


def test_choice_ui_sink_streams_content_to_destination():
    choice = SpyChoice()
    sink = ChoiceUiSink(ChatStreamAccumulator(), destination=choice)
    sink.on_stream_start()
    sink.on_delta(NormalizedChoiceDelta(content="hello", tool_calls=[]))
    assert "\n\r" in choice.append_content_calls
    assert "hello" in choice.append_content_calls


def test_stage_wrapper_ui_sink_noop_without_wrapper():
    sink = StageWrapperUiSink(stage_wrapper=None)
    sink.on_stream_start()
    sink.on_delta(NormalizedChoiceDelta(content="x", tool_calls=[]))


def test_stage_wrapper_ui_sink_streams_content():
    wrap = DummyStageWrapper()
    sink = StageWrapperUiSink(stage_wrapper=wrap)
    sink.on_stream_start()
    sink.on_delta(NormalizedChoiceDelta(content="body", tool_calls=[]))
    wrap.stage_mock.append_content.assert_any_call("> #### Response:\n")
    wrap.stage_mock.append_content.assert_any_call("body")


def test_choice_ui_opens_tool_stage_stage_wrapper_does_not():
    choice = SpyChoice()
    wrap = DummyStageWrapper()
    tool_delta = _tool_delta()

    ChoiceUiSink(ChatStreamAccumulator(), destination=choice).on_delta(tool_delta)
    assert len(choice.created_stages) == 1

    StageWrapperUiSink(stage_wrapper=wrap).on_delta(tool_delta)
    wrap.stage_mock.create_stage.assert_not_called()


def test_accumulation_sink_records_annotations():
    acc = ChatStreamAccumulator()
    annotation = {"target": {"selector": "cit#e37335"}}
    AccumulationSink(acc).on_delta(
        NormalizedChoiceDelta(content=None, tool_calls=[], annotations=(annotation,))
    )
    assert acc.annotations == [annotation]


def _custom_delta(form_schema=None, state=None) -> NormalizedChoiceDelta:
    return NormalizedChoiceDelta(
        custom=NormalizedCustomContent(
            attachments=[], stage_entries=[], state=state, form_schema=form_schema
        ),
        tool_calls=[],
    )


def test_accumulation_sink_keeps_form_schema_across_chunks_without_it():
    """A chunk carrying only state/attachments must not wipe the accumulated form_schema."""
    acc = ChatStreamAccumulator()
    sink = AccumulationSink(acc)
    sink.on_delta(_custom_delta(form_schema={"type": "object"}))
    assert acc.form_schema == {"type": "object"}

    sink.on_delta(_custom_delta(state={"k": 1}))
    assert acc.form_schema == {"type": "object"}


def test_accumulation_sink_empty_form_schema_clears():
    """form_schema: {} is a real payload and must clear the accumulated schema."""
    acc = ChatStreamAccumulator()
    sink = AccumulationSink(acc)
    sink.on_delta(_custom_delta(form_schema={"type": "object"}))
    sink.on_delta(_custom_delta(form_schema={}))
    assert acc.form_schema == {}


def _attachment_delta(*urls: str) -> NormalizedChoiceDelta:
    return NormalizedChoiceDelta(
        custom=NormalizedCustomContent(
            attachments=[Attachment(url=url, type="image/png") for url in urls],
            stage_entries=[],
            state=None,
        )
    )


def test_choice_ui_sink_drops_attachment_rejected_by_filter():
    choice = SpyChoice()
    blocked_url = "https://dial-core/uploads/blocked.png"
    sink = ChoiceUiSink(
        ChatStreamAccumulator(),
        destination=choice,
        attachment_filter=lambda a: a.url != blocked_url,
    )
    sink.on_delta(_attachment_delta(blocked_url))
    assert choice.add_attachment_kwargs == []


def test_choice_ui_sink_keeps_attachment_accepted_by_filter():
    choice = SpyChoice()
    allowed_url = "https://dial-core/uploads/allowed.png"
    sink = ChoiceUiSink(
        ChatStreamAccumulator(),
        destination=choice,
        attachment_filter=lambda a: a.url == allowed_url,
    )
    sink.on_delta(_attachment_delta(allowed_url))
    assert len(choice.add_attachment_kwargs) == 1


def test_choice_ui_sink_applies_filter_per_attachment_in_same_delta():
    choice = SpyChoice()
    blocked_url = "https://dial-core/uploads/blocked.png"
    allowed_url = "https://dial-core/uploads/allowed.png"
    sink = ChoiceUiSink(
        ChatStreamAccumulator(),
        destination=choice,
        attachment_filter=lambda a: a.url != blocked_url,
    )
    sink.on_delta(_attachment_delta(blocked_url, allowed_url))
    assert len(choice.add_attachment_kwargs) == 1
    recorded = choice.add_attachment_kwargs[0]
    actual_url = recorded.get("url") or recorded["args"][0].url
    assert actual_url == allowed_url


def test_choice_ui_sink_keeps_attachments_without_filter():
    choice = SpyChoice()
    sink = ChoiceUiSink(ChatStreamAccumulator(), destination=choice)
    sink.on_delta(_attachment_delta("https://dial-core/uploads/any.png"))
    assert len(choice.add_attachment_kwargs) == 1


def test_choice_ui_sink_opens_no_stage_for_a_deferred_tool_proxy_call():
    """The wrapped tool opens its own stage; a proxy stage would be adopted and keep its name."""
    choice = SpyChoice()
    proxy = _ExecuteDeferredTool(
        stage_wrapper_builder=MagicMock(),
        tool_config=EXECUTE_DEFERRED_TOOL_CONFIG,
        perf_timer=MagicMock(),
    )
    sink = ChoiceUiSink(
        ChatStreamAccumulator(),
        destination=choice,
        tools_by_name={INTERNAL_EXECUTE_DEFERRED_TOOL_NAME: proxy},
    )

    sink.on_delta(
        NormalizedChoiceDelta(
            content=None,
            tool_calls=[
                ChoiceDeltaToolCall(
                    index=0,
                    id="call_1",
                    type="function",
                    function=ChoiceDeltaToolCallFunction(
                        name=INTERNAL_EXECUTE_DEFERRED_TOOL_NAME,
                        arguments='{"name": "crm_update", "arguments": {}}',
                    ),
                )
            ],
        )
    )

    assert choice.created_stages == []
