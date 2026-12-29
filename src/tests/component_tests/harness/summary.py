"""A human-readable Markdown summary of a cassette: what was sent to the LLM and what it answered.

Written next to the cassette (``summary.md`` in the case folder) on every recording and committed
with it, so a reviewer reads the flow without parsing the cassette. Regenerate all summaries from the existing cassettes
(no network) with ``make component_summary``.
"""

import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from tests.component_tests.harness.core_requests import TOOL_CALL_ID_HEADER, deployment_of

_TEXT_LIMIT = 300
_SYSTEM_LIMIT = 120


def _short(text: str, limit: int = _TEXT_LIMIT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[:limit]}… ({len(text):,} chars)"


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            part.get("text", f"[{part.get('type')}]") for part in content if isinstance(part, dict)
        )
    return ""


def _call(name: str, arguments: str) -> str:
    try:
        parsed = json.loads(arguments or "{}")
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        return f"`{name}({_short(arguments, 200)})`"
    args = ", ".join(
        f"{key}={json.dumps(value, ensure_ascii=False)}" for key, value in parsed.items()
    )
    return f"`{name}({_short(args, 200)})`"


def _message_line(message: dict[str, Any]) -> str:
    role = message.get("role", "?")
    text = _content_text(message.get("content"))
    if role == "system":
        return f"- **system**: {_short(text, _SYSTEM_LIMIT)}"
    if role == "tool":
        return f"- **tool result** `{message.get('tool_call_id', '')}`: {_short(text)}"
    calls = message.get("tool_calls") or []
    if role == "assistant" and calls:
        rendered = ", ".join(
            _call(c["function"]["name"], c["function"].get("arguments", "")) for c in calls
        )
        prefix = f"{_short(text)} " if text.strip() else ""
        return f"- **assistant** → {prefix}{rendered}"
    return f"- **{role}**: {_short(text)}"


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _parse_reply(body: str) -> tuple[str, list[dict[str, str]], str | None, Any]:
    """Content, tool calls, finish reason and error of a chat completion (streamed or not)."""
    if not body.lstrip().startswith("data:"):
        parsed = _json(body)
        if not isinstance(parsed, dict):
            return "", [], None, _short(body)
        message = (parsed.get("choices") or [{}])[0]
        calls = [
            {"name": c["function"]["name"], "arguments": c["function"].get("arguments", "")}
            for c in (message.get("message") or {}).get("tool_calls") or []
        ]
        return (
            (message.get("message") or {}).get("content") or "",
            calls,
            message.get("finish_reason"),
            parsed.get("error"),
        )
    content, finish, error = "", None, None
    calls: list[dict[str, str]] = []
    for line in body.splitlines():
        payload = line.removeprefix("data:").strip()
        if not line.startswith("data:") or payload == "[DONE]":
            continue
        chunk = _json(payload)
        if not isinstance(chunk, dict):
            continue
        error = chunk.get("error") or error
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            content += delta.get("content") or ""
            for update in delta.get("tool_calls") or []:
                index = update.get("index", 0)
                while len(calls) <= index:
                    calls.append({"name": "", "arguments": ""})
                function = update.get("function") or {}
                calls[index]["name"] += function.get("name") or ""
                calls[index]["arguments"] += function.get("arguments") or ""
            finish = choice.get("finish_reason") or finish
    return content, calls, finish, error


def _new_messages(
    messages: list[dict[str, Any]], previous: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if messages[: len(previous)] == previous:
        return messages[len(previous) :]
    return messages


def render_summary(cassette_path: Path, name: str | None = None) -> str:
    interactions = yaml.safe_load(cassette_path.read_text())["interactions"]
    lines: list[str] = []
    # The last messages sent per origin (top level or a tool call), so a nested LLM call made by a
    # tool does not reset what counts as "new" for the orchestrator.
    previous: dict[str | None, list[dict[str, Any]]] = {}
    llm_calls = 0
    for number, interaction in enumerate(interactions, start=1):
        request, response = interaction["request"], interaction["response"]
        path = urlsplit(request["uri"]).path
        status = response["status"]["code"]
        body = (response.get("body") or {}).get("string") or ""
        header_value = (request.get("headers") or {}).get(TOOL_CALL_ID_HEADER)
        tool_call_id = header_value[0] if isinstance(header_value, list) else header_value
        origin = f" (from tool call `{tool_call_id}`)" if tool_call_id else ""
        deployment = deployment_of(path)
        if deployment is None:
            lines.append(f"{number}. `{request['method']} {path}` → {status}{origin}")
            continue
        llm_calls += 1
        sent = _json(request.get("body") or "{}")
        sent = sent if isinstance(sent, dict) else {}
        messages = sent.get("messages") or []
        new = _new_messages(messages, previous.get(tool_call_id, []))
        previous[tool_call_id] = messages
        lines += [
            "",
            f"### {number}. LLM call {llm_calls}: `{deployment}` → {status}{origin}",
            "",
            f"**Sent** ({len(messages)} messages, {len(sent.get('tools') or [])} tools; "
            f"{'new since the previous call' if len(new) < len(messages) else 'all'}):",
            "",
            *(_message_line(message) for message in new),
            "",
        ]
        if status != 200:
            lines += [f"**Error**: {_short(body)}", ""]
            continue
        content, calls, finish, error = _parse_reply(body)
        if error:
            lines += [f"**Error**: {_short(json.dumps(error, ensure_ascii=False))}", ""]
            continue
        lines.append(f"**Model replied** (finish: `{finish}`):")
        lines.append("")
        if content.strip():
            lines.append(f"> {_short(content, 1000)}")
        lines += [f"- → {_call(call['name'], call['arguments'])}" for call in calls]
        lines.append("")
    header = [
        f"# {cassette_path.parent.name}",
        "",
        f"Generated from `{name or cassette_path.name}` on recording; do not edit. "
        f"{len(interactions)} requests to DIAL Core, {llm_calls} of them LLM calls. "
        "Long texts are shortened.",
        "",
    ]
    return "\n".join(header + lines).rstrip() + "\n"


def main(cases_root: Path) -> None:
    for cassette in sorted(cases_root.rglob("cassette.yaml")):
        summary = cassette.with_name("summary.md")
        summary.write_text(render_summary(cassette))
        sys.stdout.write(f"{summary}\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[1] / "cases")
