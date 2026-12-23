"""Worked example: trace the ``write_file`` tool in a project chat (a second flow of the same epic).

Reuses the existing unit-test helpers (``make_tool``, ``_service``) to build the real tool with
real storages; only HTTP is mocked. Import order matters: ``project_context`` first, or the
package import cycle (config <-> common) breaks.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from quickapp.common.project_context import ProjectContext  # noqa: E402,F401  (import order: avoids a cycle)
from quickapp.config.application import StageDisplayLevel  # noqa: E402
from quickapp.dial_files_tooling._tool_configs import WRITE_FILE_TOOL_CONFIG  # noqa: E402
from quickapp.dial_files_tooling._write_file_tool import _WriteFileTool  # noqa: E402
from render import OUT  # noqa: E402
from tests.unit_tests.dial_files_tooling._helpers import make_config, make_tool  # noqa: E402
from tests.unit_tests.dial_files_tooling.test_project_file_flow import (  # noqa: E402
    FILE_URL,
    PROJECT,
    _service,
)
from tracer import Tracer  # noqa: E402


@pytest.mark.asyncio
async def test_trace_write_file_in_project(httpx_mock):
    target = FILE_URL.replace("context", "artifacts")
    httpx_mock.add_response(method="GET", url=target, status_code=404)  # "does the file exist?"
    httpx_mock.add_response(method="PUT", url=target, json={})
    write = make_tool(
        _WriteFileTool,
        WRITE_FILE_TOOL_CONFIG,
        service=_service(),
        config=make_config(agent_home_dir="workspace/"),
        project=PROJECT,
    )

    with Tracer() as tracer:
        written = await write.arun(
            "call-1", stage_level=StageDisplayLevel.NONE, path="notes.md", content="hello"
        )

    assert written.content == "File written: notes.md"
    tracer.trace.save(OUT / "write_in_project.json")
