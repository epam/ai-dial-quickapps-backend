"""Unit tests of the readable recording summary."""

import json
from pathlib import Path
from typing import Any

import yaml

from tests.component_tests.harness.core_requests import TOOL_CALL_ID_HEADER
from tests.component_tests.harness.summary import render_summary

CHAT = "http://core/openai/deployments/model-a/chat/completions"


def _interaction(
    body: str, messages: list[dict[str, Any]], status: int = 200, tool_call_id: str = ""
) -> dict[str, Any]:
    headers = {TOOL_CALL_ID_HEADER: [tool_call_id]} if tool_call_id else {}
    return {
        "request": {
            "method": "POST",
            "uri": CHAT,
            "body": json.dumps({"messages": messages}),
            "headers": headers,
        },
        "response": {"status": {"code": status}, "body": {"string": body}},
    }


def _render(tmp_path: Path, *interactions: dict[str, Any]) -> str:
    cassette = tmp_path / "case" / "cassette.yaml"
    cassette.parent.mkdir()
    cassette.write_text(yaml.safe_dump({"version": 1, "interactions": list(interactions)}))
    return render_summary(cassette)


def _sse(*chunks: dict[str, Any]) -> str:
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


USER = {"role": "user", "content": "How many?"}


def test_streamed_reply_with_tool_calls(tmp_path: Path) -> None:
    body = _sse(
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "lookup"}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"function": {"arguments": '{"sku": "1"}'}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    )

    summary = _render(tmp_path, _interaction(body, [USER]))

    assert '- → `lookup(sku="1")`' in summary
    assert "finish: `tool_calls`" in summary


def test_non_streamed_reply_and_non_object_arguments(tmp_path: Path) -> None:
    body = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "content": "619",
                        "tool_calls": [{"function": {"name": "f", "arguments": "[1]"}}],
                    },
                    "finish_reason": "stop",
                }
            ]
        }
    )

    summary = _render(tmp_path, _interaction(body, [USER]))

    assert "> 619" in summary
    assert "`f([1])`" in summary


def test_an_error_streamed_with_status_200_is_shown(tmp_path: Path) -> None:
    summary = _render(tmp_path, _interaction(_sse({"error": {"message": "boom"}}), [USER]))

    assert "**Error**" in summary and "boom" in summary


def test_a_nested_call_does_not_reset_the_orchestrator_history(tmp_path: Path) -> None:
    reply = _sse({"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})
    first = [{"role": "system", "content": "s"}, USER]
    second = first + [{"role": "assistant", "content": "thinking"}]

    summary = _render(
        tmp_path,
        _interaction(reply, first),
        _interaction(reply, [{"role": "user", "content": "sub task"}], tool_call_id="call_1"),
        _interaction(reply, second),
    )

    assert summary.count("new since the previous call") == 1


def test_long_texts_are_folded_with_the_full_text_inside(tmp_path: Path) -> None:
    reply = _sse({"choices": [{"delta": {"content": "done"}, "finish_reason": "stop"}]})
    long_prompt = "Follow the rules.\n" + "word " * 200

    summary = _render(
        tmp_path, _interaction(reply, [{"role": "system", "content": long_prompt}, USER])
    )

    assert "<details><summary>Follow the rules." in summary
    assert "  word word" in summary  # the full text, indented under the list item


def test_a_tool_result_shows_its_call_and_pretty_printed_json(tmp_path: Path) -> None:
    reply = _sse({"choices": [{"delta": {"content": "137"}, "finish_reason": "stop"}]})
    call = {"id": "c1", "function": {"name": "lookup", "arguments": '{"sku": "SKU-1"}'}}
    result = {
        "role": "tool",
        "tool_call_id": "c1",
        "content": '{"sku":"SKU-1","quantity":137} [Timestamp: t]',
    }

    summary = _render(
        tmp_path, _interaction(reply, [USER, {"role": "assistant", "tool_calls": [call]}, result])
    )

    assert '- **tool result** ← `lookup(sku="SKU-1")`:' in summary
    assert (
        '  ```json\n  {\n    "sku": "SKU-1",\n    "quantity": 137\n  }\n  [Timestamp: t]\n  ```'
        in summary
    )
