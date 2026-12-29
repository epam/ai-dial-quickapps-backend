"""The app's streamed response merged into one object, with plain accessors for test asserts.

Asserts stay plain pytest ``assert`` (pytest prints the diff); partial or unordered comparisons use
dirty-equals, e.g. ``assert response.calls_of("x") == IsList(..., check_order=False)``.
"""

import json
from typing import Any

from aidial_sdk.chat_completion import Message, Role
from aidial_sdk.utils.merge_chunks import cleanup_indices, merge_chat_completion_chunks
from pydantic import BaseModel, ConfigDict

from quickapp.core.agent.models import TOOL_EXECUTION_HISTORY

# Call IDs of tool calls the app injects itself (predefined skills, timestamp, MCP resources, ...),
# not ones the model made. Keep in sync with the production prefixes: "synth_" in
# synthetic_tool_call_injector.py, SYNTHETIC_TIMESTAMP_CALL_PREFIX in timestamp_tooling, and
# synthetic_injection_probe.
_SYNTHETIC_CALL_ID_PREFIXES = ("synth_", "call_synthetic_", "synthetic_")


def _arguments(raw: str | None) -> dict[str, Any]:
    """Tool-call arguments as a dict; invalid or non-object JSON is kept raw under one key."""
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        value = None
    return value if isinstance(value, dict) else {"<invalid json>": raw}


def _text(content: Any) -> str:
    """Message content as text; a list of content parts is joined by its text parts."""
    if isinstance(content, list):
        return "".join(getattr(part, "text", None) or "" for part in content)
    return str(content or "")


class ToolCallRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    arguments: dict[str, Any]
    result: str

    @property
    def synthetic(self) -> bool:
        return self.id.startswith(_SYNTHETIC_CALL_ID_PREFIXES)

    @property
    def result_value(self) -> Any:
        """The result parsed as JSON, or the raw text when it is not JSON."""
        try:
            return json.loads(self.result)
        except ValueError:
            return self.result


class AppResponse(BaseModel):
    """The streamed response merged back into one assistant message."""

    status_code: int
    content: str = ""
    stages: list[dict[str, Any]] = []
    attachments: list[dict[str, Any]] = []
    state: dict[str, Any] = {}
    error: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status_code == 200 and self.error is None

    @property
    def tool_calls(self) -> list[ToolCallRecord]:
        """Every tool call the orchestrator executed, app-injected ones included, in order."""
        history = [Message(**step) for step in self.state.get(TOOL_EXECUTION_HISTORY) or []]
        results = {m.tool_call_id: _text(m.content) for m in history if m.role == Role.TOOL}
        return [
            ToolCallRecord(
                id=call.id,
                name=call.function.name,
                arguments=_arguments(call.function.arguments),
                result=results.get(call.id, ""),
            )
            for message in history
            if message.role == Role.ASSISTANT and message.tool_calls
            for call in message.tool_calls
        ]

    def calls_of(
        self, name: str, /, *, include_synthetic: bool = False, **arguments: Any
    ) -> list[dict[str, Any]]:
        """Calls of one tool as ``{"args": ..., "result": ...}``, the result parsed from JSON.

        Keyword arguments keep only the calls with those argument values. Calls the app injects
        itself are skipped unless ``include_synthetic``.
        """
        return [
            {"args": call.arguments, "result": call.result_value}
            for call in self.tool_calls
            if call.name == name
            and (include_synthetic or not call.synthetic)
            and all(call.arguments.get(key) == value for key, value in arguments.items())
        ]


def parse_stream(status_code: int, text: str) -> AppResponse:
    """Merges the SSE chunks of a streamed chat completion into one ``AppResponse``.

    Chunks are merged the way DIAL clients do it (aidial-sdk): strings concatenate, indexed lists
    (stages, attachments) merge by ``index``. An error chunk ends up in ``error``.
    """
    chunks: list[dict[str, Any]] = []
    error: dict[str, Any] | None = None
    for line in text.splitlines():
        payload = line.removeprefix("data:").strip()
        if not line.startswith("data:") or payload == "[DONE]":
            continue
        chunk = json.loads(payload)
        if "error" in chunk:
            error = chunk["error"]
        else:
            chunks.append(chunk)
    merged = cleanup_indices(merge_chat_completion_chunks({}, *chunks))
    delta = (merged.get("choices") or [{}])[0].get("delta") or {}
    custom = delta.get("custom_content") or {}
    return AppResponse(
        status_code=status_code,
        content=delta.get("content") or "",
        stages=custom.get("stages") or [],
        attachments=custom.get("attachments") or [],
        state=custom.get("state") or {},
        error=error,
    )
