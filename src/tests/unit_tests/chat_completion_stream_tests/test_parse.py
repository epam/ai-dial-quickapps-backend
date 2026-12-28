"""Tests for ``quickapp.common.chat_completion_stream.parse``."""

from types import SimpleNamespace

import pytest
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall, ChoiceDeltaToolCallFunction

from quickapp.common.chat_completion_stream.models import ChunkUsageFootprint
from quickapp.common.chat_completion_stream.parse import (
    NormalizedCustomContentBuilder,
    parse_chat_completion_chunk,
)


def test_parse_chunk_usage_only_no_choices():
    usage = SimpleNamespace(prompt_tokens=3, completion_tokens=5)
    chunk = SimpleNamespace(usage=usage, choices=[])

    footprint, deltas = parse_chat_completion_chunk(chunk)

    assert footprint is not None
    assert isinstance(footprint, ChunkUsageFootprint)
    assert footprint.prompt_tokens == 3
    assert footprint.completion_tokens == 5
    assert deltas == []


def test_parse_chunk_no_usage_no_choices():
    chunk = SimpleNamespace(usage=None, choices=[])

    footprint, deltas = parse_chat_completion_chunk(chunk)

    assert footprint is None
    assert deltas == []


def test_parse_chunk_missing_choices_attribute():
    chunk = SimpleNamespace(usage=None)

    footprint, deltas = parse_chat_completion_chunk(chunk)

    assert footprint is None
    assert deltas == []


def test_parse_chunk_content_delta():
    delta = SimpleNamespace(content="hello", custom_content=None, tool_calls=None)
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    footprint, deltas = parse_chat_completion_chunk(chunk)

    assert footprint is None
    assert len(deltas) == 1
    assert deltas[0].content == "hello"
    assert deltas[0].custom is None
    assert deltas[0].tool_calls == ()


def test_parse_chunk_keeps_finish_reason():
    delta = SimpleNamespace(content="hi", custom_content=None, tool_calls=None)
    chunk = SimpleNamespace(
        usage=None, choices=[SimpleNamespace(delta=delta, finish_reason="length")]
    )

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].finish_reason == "length"


def test_parse_chunk_empty_delta_with_finish_reason_is_kept():
    chunk = SimpleNamespace(
        usage=None, choices=[SimpleNamespace(delta=None, finish_reason="length")]
    )

    _, deltas = parse_chat_completion_chunk(chunk)

    assert len(deltas) == 1
    assert deltas[0].finish_reason == "length"
    assert deltas[0].content is None


def test_parse_chunk_custom_content_stages_and_state():
    delta = SimpleNamespace(
        content=None,
        custom_content={
            "stages": [{"index": 0, "name": "Thinking"}],
            "state": {"k": 1},
        },
        tool_calls=None,
    )
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert len(deltas) == 1
    custom = deltas[0].custom
    assert custom is not None
    assert custom.state == {"k": 1}
    assert custom.stage_entries == [(0, {"index": 0, "name": "Thinking"})]


def test_parse_chunk_tool_calls_list_normalized_to_tuple():
    tc = ChoiceDeltaToolCall(
        index=0,
        id="id-1",
        function=ChoiceDeltaToolCallFunction(name="fn", arguments=None),
        type="function",
    )
    delta = SimpleNamespace(content=None, custom_content=None, tool_calls=[tc])
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].tool_calls == (tc,)


def test_parse_chunk_tool_calls_tuple_preserved():
    tc = ChoiceDeltaToolCall(
        index=0,
        id="id-2",
        function=ChoiceDeltaToolCallFunction(name="g", arguments=None),
        type="function",
    )
    delta = SimpleNamespace(content=None, custom_content=None, tool_calls=(tc,))
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].tool_calls == (tc,)


def test_parse_chunk_empty_delta_skipped():
    choice = SimpleNamespace(delta=None)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas == []


@pytest.mark.parametrize(
    "raw_state,expect_state",
    [
        ({}, None),
        (None, None),
    ],
)
def test_normalized_custom_content_builder_ignores_empty_or_missing_state(raw_state, expect_state):
    built = (
        NormalizedCustomContentBuilder().add_stages([{"name": "S"}]).set_state(raw_state).build()
    )
    assert built is not None
    assert built.state is expect_state


def test_normalized_custom_content_builder_add_attachments_non_list_no_op():
    b = NormalizedCustomContentBuilder().add_attachments("not-a-list").add_stages([{"name": "x"}])
    built = b.build()
    assert built is not None
    assert built.attachments == []


def test_normalized_custom_content_builder_build_empty_returns_none():
    assert NormalizedCustomContentBuilder().build() is None


def test_parse_chunk_falsy_custom_content_string_returns_no_custom():
    delta = SimpleNamespace(content="x", custom_content="unexpected-string", tool_calls=None)
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].custom is None


def _annotation_chunk(custom_fields):
    delta = SimpleNamespace(
        content=None, custom_content=None, tool_calls=None, custom_fields=custom_fields
    )
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=delta)])


def test_parse_chunk_reads_custom_fields_annotations():
    annotation = {
        "target": {"selector": {"type": "CssSelector", "value": "cit#e37335"}},
        "body": {"title": "Doc", "quote": "the quote", "source": {"url": "https://x/y"}},
    }
    _, deltas = parse_chat_completion_chunk(_annotation_chunk({"annotations": [annotation]}))

    assert deltas[0].annotations == (annotation,)


def test_parse_chunk_annotations_skips_non_dict_entries():
    _, deltas = parse_chat_completion_chunk(
        _annotation_chunk({"annotations": [{"target": {}}, "not-a-dict", None]})
    )

    assert deltas[0].annotations == ({"target": {}},)


@pytest.mark.parametrize(
    "custom_fields",
    [None, "not-a-dict", {}, {"annotations": None}, {"annotations": "not-a-list"}],
)
def test_parse_chunk_annotations_absent_or_malformed(custom_fields):
    _, deltas = parse_chat_completion_chunk(_annotation_chunk(custom_fields))

    assert deltas[0].annotations == ()


def test_parse_chunk_without_custom_fields_attribute():
    delta = SimpleNamespace(content="hi", custom_content=None, tool_calls=None)
    chunk = SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=delta)])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].annotations == ()


def test_parse_chunk_usage_per_model_from_model_extra():
    chunk = SimpleNamespace(
        usage=None,
        choices=[],
        model_extra={
            "statistics": {
                "usage_per_model": [
                    {"index": 0, "model": "gpt-5", "prompt_tokens": 10, "completion_tokens": 2},
                    {
                        "index": 1,
                        "model": "gpt-image-1",
                        "prompt_tokens": 1,
                        "completion_tokens": 3,
                    },
                ]
            }
        },
    )

    footprint, deltas = parse_chat_completion_chunk(chunk)

    assert footprint is not None
    assert footprint.prompt_tokens is None
    assert [(m.model, m.prompt_tokens, m.completion_tokens) for m in footprint.per_model] == [
        ("gpt-5", 10, 2),
        ("gpt-image-1", 1, 3),
    ]
    assert deltas == []


def test_parse_chunk_ignores_malformed_usage_per_model():
    chunk = SimpleNamespace(
        usage=None,
        choices=[],
        model_extra={"statistics": {"usage_per_model": [{"prompt_tokens": 1}, "junk"]}},
    )

    footprint, _ = parse_chat_completion_chunk(chunk)

    assert footprint is None


def test_parse_chunk_custom_content_form_schema():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    delta = SimpleNamespace(content=None, custom_content={"form_schema": schema}, tool_calls=None)
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].custom is not None
    assert deltas[0].custom.form_schema == schema


def test_parse_chunk_custom_content_empty_form_schema_is_kept():
    # {} is a valid "clear the form" signal, distinct from absent form_schema
    delta = SimpleNamespace(content=None, custom_content={"form_schema": {}}, tool_calls=None)
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].custom is not None
    assert deltas[0].custom.form_schema == {}


def test_parse_chunk_custom_content_without_form_schema():
    delta = SimpleNamespace(content=None, custom_content={"state": {"k": 1}}, tool_calls=None)
    choice = SimpleNamespace(delta=delta)
    chunk = SimpleNamespace(usage=None, choices=[choice])

    _, deltas = parse_chat_completion_chunk(chunk)

    assert deltas[0].custom is not None
    assert deltas[0].custom.form_schema is None


def test_normalized_custom_content_builder_form_schema_non_dict_ignored():
    built = NormalizedCustomContentBuilder().set_form_schema("not-a-dict").build()
    assert built is None
