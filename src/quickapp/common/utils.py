import hashlib
import logging
import mimetypes
import re
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from quickapp.config.tools.const import ALL_MIME_TYPES

logger = logging.getLogger(__name__)


_INVALID_TOOLNAME_CHARS_REGEXP: re.Pattern[str] = re.compile(r"[^a-zA-Z0-9_-]+")


# Normalize propagation types (split wildcards like 'image/*' for matching)
def matches_type(mime_type: str | None, allowed_mime_types: list[str] | None) -> bool:
    if mime_type is None:
        logger.warning(
            f"The mime_type is None, for the match check. Allowed_mime_types: {allowed_mime_types}"
        )
        return False
    if allowed_mime_types is None:
        return False
    for mt in allowed_mime_types:
        if mt == ALL_MIME_TYPES:  # catch-all wildcard
            return True
        if mt.endswith("/*"):
            if mime_type.startswith(mt[:-1]):  # e.g. "image/*" matches "image/png"
                return True
        elif mime_type == mt:
            return True
    return False


def fenced_code_block(text: str, language: str = "") -> str:
    """Wrap ``text`` in a Markdown fenced code block that survives nested fences.

    Per CommonMark, a fenced block is closed by a line with at least as many
    backticks as its opening fence. Content that itself contains ``` runs (a skill
    body, a markdown file) would otherwise break out of a fixed triple-backtick
    fence and corrupt the rendered stage. Open with a fence one backtick longer
    than the longest backtick run in ``text`` (minimum three).
    """
    longest_run = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest_run + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def posix_path_last_segment(path: str) -> str:
    """Return the final segment of a POSIX-style path (``/`` separators only).

    For DIAL ``files/...`` URLs and similar strings; uses :class:`pathlib.PurePosixPath`
    instead of :func:`os.path.basename` so behavior does not depend on OS path rules.
    Trailing slashes are normalized away by ``pathlib`` (e.g. ``files/bucket/`` →
    segment ``bucket``). If ``.name`` is empty, returns the stripped path as a fallback.
    """
    stripped = path.strip()
    name = PurePosixPath(stripped).name
    return name if name else stripped


def substitute_media_type(
    mime_type: str | None,
    mapping: dict[str, str],
) -> str | None:
    """Apply media type substitution"""
    if mime_type is None:
        return None
    return mapping.get(mime_type, mime_type)


def sanitize_toolname(input_str: str) -> str:
    """
    Sanitizes a non-empty string to match the pattern ^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$

    Invalid characters are replaced with '_'; a name that doesn't start with
    a letter or an underscore is prefixed with '_' (some providers, e.g.
    Gemini, reject such function names, even though OpenAI and Anthropic
    allow them); the result is truncated to 64 characters.

    An empty input is returned as-is.
    """
    sanitized = _INVALID_TOOLNAME_CHARS_REGEXP.sub('_', input_str)
    if sanitized and not (sanitized[0].isalpha() or sanitized[0] == "_"):
        sanitized = f"_{sanitized}"
    sanitized = sanitized[:64]
    return sanitized


def prefixed_toolname(prefix: str, tool: str) -> str:
    """
    Builds the tool name ``{prefix}_{tool}``.

    A name that fits in 64 characters is returned sanitized. A longer one becomes
    ``{prefix_cut}_{hash4}_{tool}``: the prefix is cut first (down to 8 chars), and the
    4-char hash of the full name keeps names unique. ``sanitize_toolname`` then cuts the tool
    name if it still does not fit.
    """
    raw = f"{prefix}_{tool}"
    if len(raw) <= 64:
        return sanitize_toolname(raw)
    # 58 = 64 minus two separators and the 4-char hash; the tool takes what it needs,
    # the prefix gets the rest, but never fewer than 8 chars
    prefix_cut = prefix[: max(8, 58 - len(tool))]
    # hash of the full name tells apart tools whose cut parts are the same
    hash4 = hashlib.sha256(raw.encode()).hexdigest()[:4]
    return sanitize_toolname(f"{prefix_cut}_{hash4}_{tool}")


def sanitize_filename(filename: str, replacement: str = "-") -> str:
    # Replace invalid characters with the replacement character
    sanitized = re.sub(r'[\\/:*?"<>|\s]', replacement, filename)
    return sanitized


# Office MIME types that ``mimetypes.guess_extension`` misses when the OS has no
# ``/etc/mime.types`` (python:*-alpine / python:*-slim). Covered by the Alpine
# ``mailcap`` package in Docker; this map keeps behaviour correct without it.
_MIME_TYPE_TO_EXTENSION_FALLBACK: dict[str, str] = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/msword": ".doc",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.ms-powerpoint": ".ppt",
}


def guess_attachment_extension(mime_type: str | None) -> str:
    """Return a filename extension for ``mime_type``, or ``""`` if unknown.

    Strips Content-Type parameters (e.g. ``; charset=utf-8``) before lookup.
    Falls back to a small Office MIME map when the stdlib mime DB has no entry
    (common on Alpine/slim images without ``/etc/mime.types``).
    """
    if mime_type is None:
        return ""
    base_type = mime_type.split(";", 1)[0].strip()
    if not base_type:
        return ""
    extension = mimetypes.guess_extension(base_type)
    if not extension:
        extension = _MIME_TYPE_TO_EXTENSION_FALLBACK.get(base_type, "")
    return extension or ""


def generate_attachment_filename(mime_type: str | None, base_filename: str = "quick-app"):
    extension = guess_attachment_extension(mime_type)
    timestamp = datetime.now().isoformat(timespec='microseconds')
    filename = f"{base_filename}-{timestamp}{extension}"
    return sanitize_filename(filename)


def filename_from_url_path(url: str) -> str | None:
    """Return the URL-decoded last path segment of ``url``, or ``None`` if absent."""
    try:
        path = urlsplit(url).path
    except ValueError:
        return None
    if not path:
        return None
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if not last:
        return None
    return unquote(last) or None


def canonical_url(url: str) -> str:
    """A relative DIAL URL with each segment percent-encoded, the form Core lists.

    Segments are decoded first, so a decoded (``My Project``) and an encoded (``My%20Project``)
    spelling converge without double-encoding. An absolute URL is returned unchanged.
    """
    if urlsplit(url).netloc:
        return url
    return "/".join(quote(unquote(segment), safe="") for segment in url.split("/"))


def readable_url(url: str) -> str:
    """A relative DIAL URL with each segment decoded (``My Project``), for the model and the
    stage titles.

    ``canonical_url`` turns it back into the same URL. When it can't (a name with ``%``
    escapes or an encoded ``/``), the canonical form is returned.
    """
    canonical = canonical_url(url)
    decoded = "/".join(unquote(segment) for segment in canonical.split("/"))
    return decoded if canonical_url(decoded) == canonical else canonical


def to_plain_dict(obj: Any, _seen: set[int] | None = None) -> Any:
    """
    Recursively convert an object into plain JSON-serializable structures.

    Behavior:
    - Preserves JSON primitives (str, int, float, bool) as-is.
    - Returns an empty dict for top-level None (backwards-compatible).
    - Converts Pydantic v2 models using `model_dump(exclude_none=True)`,
      then recurses.
    - Recursively converts dicts, lists, tuples, sets and mapping-like objects,
      dropping entries with None or empty dict values.
    - Attempts `dict(obj)` for iterable-of-pairs fallback.
    - Avoids infinite recursion using `_seen`.
    - On failure returns an empty dict.
    """
    if _seen is None:
        _seen = set()

    try:
        obj_id = id(obj)
    except Exception:
        obj_id = None

    if obj_id is not None:
        if obj_id in _seen:
            return {}
        _seen.add(obj_id)

    # None -> empty dict (preserve previous top-level behavior)
    if obj is None:
        return {}

    # Primitive JSON types are returned unchanged
    if isinstance(obj, (str, int, float, bool)):
        return obj

    # Pydantic v2
    if hasattr(obj, "model_dump") and callable(getattr(obj, "model_dump")):
        try:
            dumped = obj.model_dump(exclude_none=True)
        except Exception:
            try:
                dumped = obj.model_dump()
            except Exception:
                return {}
        return to_plain_dict(dumped, _seen)

    # Mapping / dict -> recurse and drop None/empty values
    if isinstance(obj, dict):
        result: dict = {}
        for k, v in obj.items():
            normalized = to_plain_dict(v, _seen)
            if normalized is None or normalized == {}:
                continue
            result[k] = normalized
        return result

    # Iterable containers -> normalize elements and return list (drop empty/None)
    if isinstance(obj, (list, tuple, set)):
        normalized_list = []
        for item in obj:
            n = to_plain_dict(item, _seen)
            if n is None or n == {}:
                continue
            normalized_list.append(n)
        return normalized_list

    # Try to coerce mapping-like via dict() and recurse
    try:
        coerced = dict(obj)
        return to_plain_dict(coerced, _seen)
    except Exception:
        pass

    # As a last resort, return the object if JSON-serializable, else empty dict
    try:
        import json

        json.dumps(obj)
        return obj
    except Exception:
        return {}
