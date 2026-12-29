"""The untrusted-content envelope: format and marker id.

The id is a pure function of the tool call id and the wrapped text. It needs no secret, so it is
the same on every replica and in every request. That keeps the bytes sent for a historical tool
message identical across turns, which the prompt cache and Claude thinking-block replay rely on.
Because the id covers the text itself, content cannot carry a valid closing tag: the tag would
have to contain a hash of the text that contains it.
"""

import hashlib
import re

ENVELOPE_TAG = "untrusted_content"
UNKNOWN_SOURCE = "unknown"

_ID_HEX_LENGTH = 16  # 64 bits: out of reach of an offline search even for a guessable call id
_DOMAIN = b"quickapps.untrusted_content.v1\x00"
_SOURCE_NAME_MAX_LENGTH = 64
_UNSAFE_SOURCE_CHARS = re.compile(r"[^A-Za-z0-9_.:-]")


def sanitize_source_name(name: str) -> str:
    """Restrict a tool name to characters that cannot break out of the ``source`` attribute."""
    return _UNSAFE_SOURCE_CHARS.sub("_", name)[:_SOURCE_NAME_MAX_LENGTH]


def marker_id(tool_call_id: str, text: str) -> str:
    digest = hashlib.sha256()
    digest.update(_DOMAIN)
    digest.update(tool_call_id.encode("utf-8", "surrogatepass"))
    digest.update(b"\x00")
    digest.update(text.encode("utf-8", "surrogatepass"))
    return digest.hexdigest()[:_ID_HEX_LENGTH]


def wrap_untrusted(text: str, source: str, tool_call_id: str) -> str:
    """Wrap ``text`` in the envelope. The text itself is kept byte for byte."""
    marker = marker_id(tool_call_id, text)
    return (
        f'<{ENVELOPE_TAG} source="{source}" id="{marker}">\n'
        f"{text}\n"
        f'</{ENVELOPE_TAG} id="{marker}">'
    )
