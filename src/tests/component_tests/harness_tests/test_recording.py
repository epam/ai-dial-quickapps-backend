"""Unit tests of the component-test recorder: replay key, scrubbing, serializer, keep-only-on-pass,
and a real record → replay round trip against a local HTTP server."""

import json
from collections.abc import Generator
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import yaml
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from vcr import serialize as vcr_serialize
from vcr.request import Request as VcrRequest

from quickapp.common.tool_call_context import current_tool_call_id
from tests.component_tests.harness.core_requests import TOOL_CALL_ID_HEADER
from tests.component_tests.harness.recording import (
    Recording,
    _ReadableYamlSerializer,
    _scrub_request,
    interaction_key,
    recording,
)
from tests.test_servers.live import LIVE_SERVER_NETLOCS, live_server

CHAT_PATH = "/openai/deployments/model-a/chat/completions"


def _chat_request(
    user: str, system: str = "You are helpful.", tool_call_id: str = ""
) -> VcrRequest:
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    headers = {TOOL_CALL_ID_HEADER: tool_call_id} if tool_call_id else {}
    return VcrRequest("POST", f"http://core{CHAT_PATH}?api-version=1", json.dumps(body), headers)


class TestInteractionKey:
    def test_chat_key_ignores_the_system_prompt(self) -> None:
        assert interaction_key(_chat_request("hi", system="A")) == interaction_key(
            _chat_request("hi", system="B")
        )

    def test_chat_key_depends_on_the_first_user_message_and_tool_call_id(self) -> None:
        base = interaction_key(_chat_request("hi"))
        assert base[:2] == ("chat", "model-a")
        assert interaction_key(_chat_request("bye")) != base
        assert interaction_key(_chat_request("hi", tool_call_id="call_1")) != base

    def test_other_requests_mask_generated_path_segments(self) -> None:
        request = VcrRequest(
            "GET", "http://core/v1/files/0b8e6c1e-4a1c-4c55-9a33-2f8f1d1b6f0e/a.txt", "", {}
        )
        assert interaction_key(request) == ("GET", "/v1/files/<id>/a.txt", "")


class TestScrubRequest:
    def test_replaces_the_host_and_drops_headers_outside_the_allowlist(self) -> None:
        request = VcrRequest(
            "GET",
            "https://dev-core.example:8443/v1/bucket?x=1",
            "",
            {"Api-Key": "secret", "Authorization": "Bearer t", "content-type": "application/json"},
        )

        scrubbed = _scrub_request(request)

        assert scrubbed is not None
        assert scrubbed.uri == "http://core/v1/bucket?x=1"
        assert dict(scrubbed.headers) == {"content-type": "application/json"}

    def test_adds_the_current_tool_call_id(self) -> None:
        token = current_tool_call_id.set("call_7")
        try:
            scrubbed = _scrub_request(VcrRequest("GET", "http://core/v1/bucket", "", {}))
        finally:
            current_tool_call_id.reset(token)

        assert scrubbed is not None
        assert scrubbed.headers[TOOL_CALL_ID_HEADER] == "call_7"

    def test_skips_live_test_servers(self) -> None:
        LIVE_SERVER_NETLOCS.add("127.0.0.1:9")
        try:
            assert _scrub_request(VcrRequest("GET", "http://127.0.0.1:9/mcp", "", {})) is None
        finally:
            LIVE_SERVER_NETLOCS.discard("127.0.0.1:9")


def test_serializer_keeps_bodies_readable_and_round_trips() -> None:
    request = VcrRequest("POST", "http://core/x", b'{"a": 1}', {})
    response = {
        "status": {"code": 200, "message": "OK"},
        "headers": {},
        "body": {"string": b"data: one\n\ndata: [DONE]\n"},
    }

    text = vcr_serialize.serialize(
        {"requests": [request], "responses": [response]}, _ReadableYamlSerializer
    )
    requests, responses = vcr_serialize.deserialize(text, _ReadableYamlSerializer)

    assert "!!binary" not in text
    assert yaml.safe_load(text)["interactions"][0]["response"]["body"]["string"].startswith(
        "data: one"
    )
    assert requests[0].body == b'{"a": 1}'
    assert responses[0]["body"]["string"] == b"data: one\n\ndata: [DONE]\n"


class TestKeepOnlyOnPass:
    def test_a_kept_recording_replaces_the_committed_file(self, tmp_path: Path) -> None:
        final = tmp_path / "notes.md"
        final.write_text("old")
        recorded = Recording()
        recorded.stage(final).write_text("new")

        recorded.keep = True
        recorded._finish()

        assert final.read_text() == "new"
        assert list(tmp_path.iterdir()) == [final]

    def test_a_failed_recording_leaves_the_committed_file(self, tmp_path: Path) -> None:
        final = tmp_path / "notes.md"
        final.write_text("old")
        recorded = Recording()
        recorded.stage(final).write_text("new")

        recorded._finish()

        assert final.read_text() == "old"
        assert list(tmp_path.iterdir()) == [final]


async def _echo(request: Request) -> JSONResponse:
    body = await request.json()
    return JSONResponse({"echo": body["messages"][-1]["content"]})


@pytest.fixture
def core_url() -> Generator[str]:
    """A stand-in for DIAL Core that the recorder must record (so not a registered live server)."""
    with live_server(Starlette(routes=[Route(CHAT_PATH, _echo, methods=["POST"])])) as url:
        LIVE_SERVER_NETLOCS.discard(urlsplit(url).netloc)
        yield url


def _ask(
    url: str, user: str, *, system: str = "Be brief.", tools: tuple[str, ...] = ()
) -> httpx.Response:
    body = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "tools": [{"type": "function", "function": {"name": name}} for name in tools],
    }
    with httpx.Client() as client:
        return client.post(f"{url}{CHAT_PATH}", json=body)


class TestRoundTrip:
    def test_records_then_replays_without_the_server(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        with recording(cassette) as recorded:
            assert _ask(core_url, "ping").json() == {"echo": "ping"}
            recorded.keep = True

        assert cassette.exists()
        assert core_url not in cassette.read_text()

        monkeypatch.delenv("RECORD")
        with recording(cassette):
            replayed = _ask("http://unreachable.invalid", "ping")
        assert replayed.json() == {"echo": "ping"}

    def test_a_failed_recording_writes_no_cassette(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        with recording(cassette):
            _ask(core_url, "ping")

        assert not cassette.exists()

    def test_replay_fails_on_a_request_missing_from_the_cassette(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        with recording(cassette) as recorded:
            _ask(core_url, "ping")
            recorded.keep = True
        monkeypatch.delenv("RECORD")

        with pytest.raises(AssertionError, match="re-record this case"):
            with recording(cassette):
                _ask("http://unreachable.invalid", "a different question")

    def test_replay_fails_when_an_llm_request_changes_structure(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        with recording(cassette) as recorded:
            _ask(core_url, "ping", tools=("lookup",))
            recorded.keep = True
        monkeypatch.delenv("RECORD")

        with pytest.raises(AssertionError, match=r"LLM request #0 changed: new tools \[.extra.\]"):
            with recording(cassette):
                _ask("http://unreachable.invalid", "ping", tools=("lookup", "extra"))

    def test_replay_ignores_a_text_change(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        with recording(cassette) as recorded:
            _ask(core_url, "ping", system="Be brief.")
            recorded.keep = True
        monkeypatch.delenv("RECORD")

        with recording(cassette):
            _ask("http://unreachable.invalid", "ping", system="Talk like a pirate.")

    def test_replay_fails_when_a_recorded_request_is_never_made(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        with recording(cassette) as recorded:
            _ask(core_url, "ping")
            recorded.keep = True
        monkeypatch.delenv("RECORD")

        with pytest.raises(AssertionError, match="never requested"):
            with recording(cassette):
                pass

    def test_a_recording_that_leaks_the_api_key_is_not_saved(
        self, core_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        monkeypatch.setenv("RECORD", "1")
        monkeypatch.setenv("DIAL_API_KEY", "leaky-key-123")

        with pytest.raises(AssertionError, match="DIAL_API_KEY"):
            with recording(cassette) as recorded:
                _ask(core_url, "my key is leaky-key-123")
                recorded.keep = True

        assert not cassette.exists()

    def test_a_passed_recording_without_requests_removes_the_old_cassette(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cassette = tmp_path / "cassette.yaml"
        cassette.write_text("interactions: []\n")
        monkeypatch.setenv("RECORD", "1")

        with recording(cassette) as recorded:
            recorded.keep = True

        assert not cassette.exists()

    def test_the_leak_check_covers_every_staged_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("RECORD", "1")
        monkeypatch.setenv("DIAL_URL", "https://dev-core.example:8443")
        notes = tmp_path / "notes.md"

        with pytest.raises(AssertionError, match="DIAL_URL host"):
            with recording(tmp_path / "cassette.yaml") as recorded:
                recorded.stage(notes).write_text("content: see dev-core.example")
                recorded.keep = True

        assert not notes.exists()
