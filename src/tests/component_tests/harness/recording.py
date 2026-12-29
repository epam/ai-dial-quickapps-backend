"""Record/replay of DIAL Core traffic for component tests.

Record mode (``RECORD=1``) sends every Core request to the real DIAL Core from ``.env`` and saves
the exchanges to a cassette. Replay mode (default) serves them back with no network. Requests to
the local REST/MCP test servers (``tests.test_servers.live``) are never recorded and
always run live. A DIAL Core on localhost (the local docker stack) is recorded like any other.

Matching never looks at our prompts or tool definitions, so a prompt change cannot cause a miss:

- chat completions: deployment + hash of the first user message + current ``tool_call_id``;
- anything else: method + path with generated segments masked + current ``tool_call_id``.

Each recorded interaction is played once, in order, so position counts only within a key.

Replay also compares each LLM request with the recorded one by structure (message roles, tool
calls, tool names): the recorded answer would otherwise hide a request that changed. Text is not
compared, so a prompt change still passes.
"""

import hashlib
import json
import os
import re
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import vcr
import yaml
from vcr.cassette import Cassette
from vcr.record_mode import RecordMode
from vcr.request import Request as VcrRequest

from quickapp.common.tool_call_context import current_tool_call_id
from tests.component_tests.harness.core_requests import TOOL_CALL_ID_HEADER, deployment_of
from tests.component_tests.harness.summary import render_summary
from tests.test_servers.live import is_live

CORE_PLACEHOLDER = "http://core"
_CORE_SCHEME, _CORE_NETLOC = urlsplit(CORE_PLACEHOLDER)[:2]
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})

_REQUEST_HEADER_ALLOWLIST = frozenset({"content-type", TOOL_CALL_ID_HEADER})
# Response headers the app reads (project files use etag and content-length).
_RESPONSE_HEADER_ALLOWLIST = frozenset(
    {"content-type", "content-length", "content-disposition", "etag"}
)
_GENERATED_SEGMENT = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|\d{10,}"
)


def is_record_mode() -> bool:
    return os.getenv("RECORD", "").lower() in ("1", "true", "yes")


def _body_json(request: VcrRequest) -> Any:
    body = request.body_bytes
    if not body:
        return None
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None


def _first_user_message_hash(request: VcrRequest) -> str:
    body = _body_json(request)
    messages = body.get("messages") if isinstance(body, dict) else None
    for message in messages if isinstance(messages, list) else []:
        if isinstance(message, dict) and message.get("role") == "user":
            content = json.dumps(message.get("content"), sort_keys=True, ensure_ascii=False)
            return hashlib.sha256(content.encode()).hexdigest()[:16]
    return ""


def interaction_key(request: VcrRequest) -> tuple[str, ...]:
    """The replay key of a request; see the module docstring."""
    path = urlsplit(request.uri).path
    tool_call_id = request.headers.get(TOOL_CALL_ID_HEADER, "")
    deployment = deployment_of(path)
    if deployment is not None:
        return ("chat", deployment, _first_user_message_hash(request), tool_call_id)
    return (request.method, _GENERATED_SEGMENT.sub("<id>", path), tool_call_id)


def _messages_and_tools(request: VcrRequest) -> tuple[list[list[str]], set[str]]:
    """An LLM request without its text: each message's role and tool calls, and the tool names."""
    body = _body_json(request) or {}
    messages = [
        [m.get("role"), *(c["function"]["name"] for c in m.get("tool_calls") or [])]
        for m in body.get("messages") or []
    ]
    return messages, {t["function"]["name"] for t in body.get("tools") or []}


def _llm_request_change(recorded: VcrRequest, live: VcrRequest) -> str:
    """How the structure of an LLM request changed since recording; empty if it did not."""
    (old_messages, old_tools), (new_messages, new_tools) = map(
        _messages_and_tools, (recorded, live)
    )
    changes = []
    if new_messages != old_messages:
        changes.append(f"messages {old_messages} -> {new_messages}")
    if new_tools - old_tools:
        changes.append(f"new tools {sorted(new_tools - old_tools)}")
    if old_tools - new_tools:
        changes.append(f"missing tools {sorted(old_tools - new_tools)}")
    return "; ".join(changes)


def _key_matcher(live: VcrRequest, recorded: VcrRequest) -> None:
    live_key, recorded_key = interaction_key(live), interaction_key(recorded)
    assert live_key == recorded_key, f"{live_key} != {recorded_key}"


def _scrub_request(request: VcrRequest) -> VcrRequest | None:
    """vcrpy's ``before_record_request``: runs on a copy of every request, live or stored."""
    if is_live(request.uri):
        return None
    parts = urlsplit(request.uri)
    request.uri = urlunsplit((_CORE_SCHEME, _CORE_NETLOC, parts.path, parts.query, ""))
    if TOOL_CALL_ID_HEADER not in request.headers:
        tool_call_id = current_tool_call_id.get()
        if tool_call_id:
            request.headers[TOOL_CALL_ID_HEADER] = tool_call_id
    for name in list(request.headers):
        if name.lower() not in _REQUEST_HEADER_ALLOWLIST:
            del request.headers[name]
    return request


def _scrub_response(response: dict[str, Any]) -> dict[str, Any]:
    # vcrpy hands over its own copy of the response.
    headers = response["headers"]
    return {
        **response,
        "headers": {k: v for k, v in headers.items() if k.lower() in _RESPONSE_HEADER_ALLOWLIST},
    }


class _BlockStringDumper(yaml.SafeDumper):
    pass


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_BlockStringDumper.add_representer(str, _represent_str)
# libyaml's loader when available: replay parses every cassette, ~10x faster than pure Python.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _ReadableYamlSerializer:
    """YAML cassettes with text bodies as readable block strings instead of ``!!binary``.

    vcrpy converts bodies to text before ``serialize`` and back to bytes after ``deserialize``.
    """

    @staticmethod
    def serialize(cassette_dict: dict[str, Any]) -> str:
        return yaml.dump(
            cassette_dict, Dumper=_BlockStringDumper, sort_keys=False, allow_unicode=True
        )

    @staticmethod
    def deserialize(cassette_string: str) -> dict[str, Any]:
        return yaml.load(cassette_string, Loader=_YAML_LOADER)


class Recording:
    """What one test sent to Core and what was missing from its cassette.

    In record mode nothing is written in place: the cassette and any other recorded file (the
    summary) go to a ``.recording`` sibling and replace the committed files only if
    the test passed (``keep``). A failed recording, e.g. a transient model error, never overwrites
    a good one. A passed recording that wrote no file (e.g. no Core requests) removes the old one.
    """

    def __init__(self) -> None:
        self.misses: list[tuple[str, ...]] = []
        self.changed_requests: list[str] = []
        self.keep = False
        self._pending: list[tuple[Path, Path]] = []

    def stage(self, final_path: Path) -> Path:
        """A temporary path to write ``final_path`` to; committed only if the test passes."""
        final_path.parent.mkdir(parents=True, exist_ok=True)
        pending = final_path.with_name(final_path.name + ".recording")
        pending.unlink(missing_ok=True)  # left over from an interrupted run
        self._pending.append((pending, final_path))
        return pending

    def _finish(self) -> None:
        for pending, final_path in self._pending:
            if not self.keep:
                pending.unlink(missing_ok=True)
            elif pending.exists():
                pending.replace(final_path)
            else:
                final_path.unlink(missing_ok=True)

    def _leaked_secrets(self) -> list[str]:
        """Recording secrets from ``.env`` that survived scrubbing in any staged file."""
        texts = [pending.read_text() for pending, _ in self._pending if pending.exists()]
        return [name for name, value in _recording_secrets() if any(value in t for t in texts)]


def _recording_secrets() -> list[tuple[str, str]]:
    """``.env`` values that must never reach a committed file: the Core host and the API key."""
    url = os.getenv("DIAL_URL", "")
    parts = urlsplit(url if "//" in url else f"//{url}")
    secrets = [
        ("the DIAL_URL host", parts.netloc),
        ("the DIAL_API_KEY value", os.getenv("DIAL_API_KEY", "")),
    ]
    # Without the port too, unless it is a local stack: local test servers share that hostname.
    if parts.hostname and parts.hostname != parts.netloc and parts.hostname not in _LOCAL_HOSTS:
        secrets.append(("the DIAL_URL host", parts.hostname))
    return [(name, value) for name, value in secrets if value]


def _replay_problems(cassette_path: Path, result: Recording) -> str | None:
    where = f"{cassette_path.parent.name}/{cassette_path.name}"
    if result.misses and not cassette_path.exists():
        return f"No cassette {where}: record this case with RECORD=1."
    problems = [f"Requests missing from {where}: {result.misses}"] if result.misses else []
    problems += result.changed_requests
    if not problems:
        return None
    return "\n".join([*problems, "The flow changed: re-record this case with RECORD=1."])


def _track_requests(cassette: Cassette, result: Recording) -> None:
    """Collect replay misses and LLM requests that differ from the recorded ones on ``result``.

    Wraps the cassette's private ``_try_play_response`` (hence the ~10.0 vcrpy pin; the round-trip
    tests catch a break): httpx calls it exactly once per live request, unlike the vcrpy filters.
    """
    play = cassette._try_play_response

    def try_play_response(request: VcrRequest) -> Any:
        live = cassette.filter_request(request)
        played_before = cassette.play_counts.copy()
        response = play(request)
        if live is None:
            return response
        if response is None:
            if cassette.write_protected:
                result.misses.append(interaction_key(live))
        elif deployment_of(urlsplit(live.uri).path) is not None:
            index = next(i for i, n in cassette.play_counts.items() if n != played_before[i])
            change = _llm_request_change(cassette.data[index][0], live)
            if change:
                result.changed_requests.append(f"LLM request #{index} changed: {change}")
        return response

    setattr(cassette, "_try_play_response", try_play_response)


@contextmanager
def recording(cassette_path: Path, summary_path: Path | None = None) -> Generator[Recording]:
    """Record or replay all Core traffic of the block, depending on ``RECORD``.

    A recording also writes a readable summary of the cassette to ``summary_path``, if given.
    """
    record = is_record_mode()
    result = Recording()
    target = result.stage(cassette_path) if record else cassette_path
    recorder = vcr.VCR(
        record_mode=RecordMode.ALL if record else RecordMode.NONE,
        match_on=["component_key"],
        before_record_request=_scrub_request,
        before_record_response=_scrub_response,
        decode_compressed_response=True,
        serializer="readable_yaml",
    )
    recorder.register_matcher("component_key", _key_matcher)
    recorder.register_serializer("readable_yaml", _ReadableYamlSerializer)

    try:
        with recorder.use_cassette(str(target), allow_playback_repeats=False) as cassette:
            _track_requests(cassette, result)
            try:
                yield result
            except Exception as error:
                problems = _replay_problems(cassette_path, result)
                if problems:
                    raise AssertionError(problems) from error
                raise
            problems = _replay_problems(cassette_path, result)
            assert not problems, problems
            if not record and not cassette.all_played:
                unplayed = [
                    interaction_key(request)
                    for index, (request, _) in enumerate(cassette.data)
                    if cassette.play_counts[index] == 0
                ]
                assert not unplayed, (
                    f"Recorded interactions never requested: {unplayed}. "
                    "The flow changed: re-record this case with RECORD=1."
                )
    finally:
        try:
            if record and result.keep and summary_path is not None and target.exists():
                result.stage(summary_path).write_text(render_summary(target, cassette_path.name))
            leaked = result._leaked_secrets() if record else []
            if leaked:
                result.keep = False
        finally:
            result._finish()
    assert not leaked, f"The recording contains {' and '.join(leaked)}; it was not saved."
