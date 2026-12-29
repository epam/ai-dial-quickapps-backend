"""Facts about recorded DIAL Core requests shared by the recorder and the summary."""

import re

TOOL_CALL_ID_HEADER = "x-recorded-tool-call-id"
"""Recorded on a Core request made from inside a tool call: the ID of that call."""

_CHAT_COMPLETIONS_PATH = re.compile(r"/deployments/([^/]+)/chat/completions$")


def deployment_of(path: str) -> str | None:
    """The deployment of a chat completions path, or ``None`` for any other request."""
    match = _CHAT_COMPLETIONS_PATH.search(path)
    return match.group(1) if match else None
