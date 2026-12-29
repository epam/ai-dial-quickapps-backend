import re
from collections.abc import Generator
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import pytest

from quickapp.common.time_provider import TimeProvider
from tests.component_tests.harness.app_client import app_client
from tests.component_tests.harness.case import ComponentCase
from tests.component_tests.harness.local_env import RECORDING_ENV, case_env, isolate_from_local_env
from tests.component_tests.harness.mcp_servers import McpServers
from tests.component_tests.harness.recording import is_record_mode, recording

_CALL_PASSED = pytest.StashKey[bool]()
_FROZEN_NOW = datetime.fromisoformat("2026-01-15T12:00:00+00:00")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "app_env(**settings): app settings (env) for a component case, set before the app is built",
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if report.when == "call":
        item.stash[_CALL_PASSED] = report.passed
    return report


@pytest.fixture(scope="session")
def mcp_servers() -> Generator[McpServers]:
    """MCP test servers, each started once per session on first use (they hold no state)."""
    with ExitStack() as stack:
        yield McpServers(stack)


def _case_dir(request: pytest.FixtureRequest) -> Path:
    """Everything recorded for one test lives in ``<module name>/<test name>/`` next to its module."""
    module = Path(request.node.path)
    name = re.sub(r"[^\w.-]+", "_", request.node.name).strip("_")
    return module.parent / module.stem / name


@pytest.fixture
def component(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, mcp_servers: McpServers
) -> Generator[ComponentCase]:
    # The app sees no settings from a local .env (harness/local_env.py); a recording keeps only
    # the Core to record against. A case asks for other settings with @pytest.mark.app_env.
    isolate_from_local_env(monkeypatch, keep=RECORDING_ENV if is_record_mode() else ())
    monkeypatch.setenv("ENABLE_PREVIEW_FEATURES", "true")
    for name, value in case_env(request.node).items():
        monkeypatch.setenv(name, value)
    # Freeze "now", so time-based tool results replay byte for byte.
    monkeypatch.setattr(TimeProvider, "now", lambda self: _FROZEN_NOW.astimezone(self.tz))
    case_dir = _case_dir(request)
    with recording(case_dir / "cassette.yaml", case_dir / "summary.md") as recorded:
        with app_client() as client:
            yield ComponentCase(client, recorded, mcp_servers)
        recorded.keep = request.node.stash.get(_CALL_PASSED, False)
