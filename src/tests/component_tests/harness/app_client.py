"""Builds the real app and talks to it the way DIAL Core does: one streaming chat request."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from starlette.testclient import TestClient

from quickapp.app_factory import AppFactory
from quickapp.config.application import ApplicationConfig
from tests.component_tests.harness.recording import CORE_PLACEHOLDER, is_record_mode
from tests.component_tests.harness.response import AppResponse, parse_stream

CHAT_COMPLETIONS_PATH = "/openai/deployments/quick_apps2/chat/completions"
_REPLAY_API_KEY = "component-test-key"


class AppClient:
    def __init__(self, client: TestClient) -> None:
        self._client = client

    def chat(self, config: ApplicationConfig, messages: list[dict[str, Any]]) -> AppResponse:
        api_key = os.getenv("DIAL_API_KEY", "") if is_record_mode() else _REPLAY_API_KEY
        response = self._client.post(
            CHAT_COMPLETIONS_PATH,
            headers={
                "Api-Key": api_key,
                "X-DIAL-APPLICATION-PROPERTIES": config.model_dump_json(exclude_none=True),
                "X-DIAL-APPLICATION-ID": "quickapps-component-test",
            },
            json={"messages": messages, "stream": True},
        )
        if not response.headers.get("content-type", "").startswith("text/event-stream"):
            return AppResponse(status_code=response.status_code, error={"body": response.text})
        return parse_stream(response.status_code, response.text)


@contextmanager
def app_client() -> Generator[AppClient]:
    """The real app from ``AppFactory``, with its lifespan running, pointed at Core.

    In replay mode Core is the cassette placeholder; in record mode it is ``DIAL_URL`` from ``.env``.
    """
    if is_record_mode():
        missing = [name for name in ("DIAL_URL", "DIAL_API_KEY") if not os.getenv(name)]
        assert not missing, f"Recording needs {' and '.join(missing)} in .env (dev DIAL Core)."
    previous_url = os.environ.get("DIAL_URL")
    if not is_record_mode():
        os.environ["DIAL_URL"] = CORE_PLACEHOLDER
    try:
        with TestClient(AppFactory.create()) as client:
            yield AppClient(client)
    finally:
        if previous_url is None:
            os.environ.pop("DIAL_URL", None)
        else:
            os.environ["DIAL_URL"] = previous_url
