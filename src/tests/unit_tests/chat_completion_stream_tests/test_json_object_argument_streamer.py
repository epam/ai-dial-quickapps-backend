"""Tests for incremental top-level JSON object walking."""

import pytest

from quickapp.common.chat_completion_stream.json_object_argument_streamer import (
    JsonObjectArgumentStreamer,
    KeyReady,
    ObjectDone,
    StringChars,
    ValueComplete,
    argument_being_written,
)


def _feed_all(chunks: list[str]):
    s = JsonObjectArgumentStreamer()
    events = []
    for chunk in chunks:
        events.extend(s.feed(chunk))
    return events, s


def test_string_field_streams_across_chunks():
    events, s = _feed_all(['{"code": "', "print(", '1)"}'])
    assert any(isinstance(e, KeyReady) and e.key == "code" for e in events)
    chars = "".join(e.text for e in events if isinstance(e, StringChars))
    assert chars == "print(1)"
    assert any(
        isinstance(e, ValueComplete) and e.key == "code" and e.value == "print(1)" for e in events
    )
    assert any(isinstance(e, ObjectDone) for e in events)
    assert s.done


def test_unescapes_string_values():
    events, _ = _feed_all([r'{"code": "a\"b\\c\n\t"}'])
    chars = "".join(e.text for e in events if isinstance(e, StringChars))
    assert chars == 'a"b\\c\n\t'


def test_nested_object_emitted_only_when_complete():
    events, _ = _feed_all(['{"cfg": {"a": 1, "b": [2, 3]}}'])
    string_events = [e for e in events if isinstance(e, StringChars)]
    assert string_events == []
    complete = [e for e in events if isinstance(e, ValueComplete)]
    assert len(complete) == 1
    assert complete[0].key == "cfg"
    assert complete[0].value == {"a": 1, "b": [2, 3]}


def test_multiple_keys_mixed_types():
    events, _ = _feed_all(['{"title": "x", "n": 3, "ok": true, "code": "y"}'])
    completes = {e.key: e.value for e in events if isinstance(e, ValueComplete)}
    assert completes == {"title": "x", "n": 3, "ok": True, "code": "y"}


def test_empty_object():
    events, s = _feed_all(["{}"])
    assert events == [ObjectDone()]
    assert s.done


def test_one_string_chars_event_per_chunk():
    s = JsonObjectArgumentStreamer()
    s.feed('{"content": "')
    events = s.feed(r"line one\nline \"two\"")
    assert events == [StringChars(key="content", text='line one\nline "two"')]


def test_string_chars_flushed_before_value_complete_within_chunk():
    events, _ = _feed_all(['{"path": "a', '.md", "content": "hel', 'lo"}'])
    assert events == [
        KeyReady(key="path"),
        StringChars(key="path", text="a"),
        StringChars(key="path", text=".md"),
        ValueComplete(key="path", value="a.md"),
        KeyReady(key="content"),
        StringChars(key="content", text="hel"),
        StringChars(key="content", text="lo"),
        ValueComplete(key="content", value="hello"),
        ObjectDone(),
    ]


def test_escape_split_across_chunks():
    events, _ = _feed_all(['{"code": "a\\', 'nb\\u00', 'e9"}'])
    string_events = [e for e in events if isinstance(e, StringChars)]
    assert string_events == [
        StringChars(key="code", text="a"),
        StringChars(key="code", text="\nb"),
        StringChars(key="code", text="é"),
    ]


def test_large_nested_object_streams_without_corruption():
    payload = '{"cfg": {"items": [' + ",".join(str(i) for i in range(5000)) + "]}}"
    events, s = _feed_all([payload[i : i + 64] for i in range(0, len(payload), 64)])
    completes = [e for e in events if isinstance(e, ValueComplete)]
    assert len(completes) == 1
    assert completes[0].key == "cfg"
    assert completes[0].value == {"items": list(range(5000))}
    assert s.done


@pytest.mark.parametrize(
    "arguments, expected",
    [
        ('{"path": "a", "content": "ab', "content"),
        ('{"cfg": {"a": 1, "b": [2', "cfg"),
        ('{"path": "a", "con', None),
        ('{"path": "a"', None),
        ('{"path": "a"}', None),
        ("", None),
    ],
)
def test_argument_being_written(arguments, expected):
    assert argument_being_written(arguments) == expected
