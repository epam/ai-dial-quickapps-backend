"""Runs local test servers (MCP, REST) live on a free localhost port.

A live server is registered in ``LIVE_SERVER_NETLOCS`` while it runs, so the component-test
recorder never records its traffic (``is_live``): tests always talk to the real local server.
"""

import socket
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urlsplit

import uvicorn
from starlette.types import ASGIApp

LIVE_SERVER_NETLOCS: set[str] = set()
"""``host:port`` of the local test servers running now."""


def is_live(uri: str) -> bool:
    """Whether ``uri`` points at a running local test server."""
    return urlsplit(uri).netloc in LIVE_SERVER_NETLOCS


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def live_server(app: ASGIApp) -> Generator[str]:
    """Serve the app on a free localhost port in a background thread; yields its base URL."""
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("Local test server did not start")
        time.sleep(0.01)
    netloc = f"127.0.0.1:{port}"
    LIVE_SERVER_NETLOCS.add(netloc)
    try:
        yield f"http://{netloc}"
    finally:
        LIVE_SERVER_NETLOCS.discard(netloc)
        server.should_exit = True
        thread.join(timeout=10)
