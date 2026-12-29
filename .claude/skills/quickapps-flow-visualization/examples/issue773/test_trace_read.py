"""Worked example: trace ``file:text::`` through the real wiring, in a project chat and outside one.

This is the TEMPLATE for a trace scenario: build the real objects (no mocks of the classes whose
flow you want to see), mock only the network (pytest-httpx), call the entry point under
``Tracer()``, assert the result (a trace of a broken scenario is worthless), save the JSON.

Run from the repository root (not collected by ``make test``)::

    PYDANTIC_V2=True poetry run pytest .claude/skills/quickapps-flow-visualization/examples/issue773/test_trace_read.py -s -p no:cacheprovider
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from aidial_client import AsyncDial

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from quickapp.common.dial_settings import DialSettings  # noqa: E402
from quickapp.common.project_context import ProjectContext  # noqa: E402
from quickapp.common.state_holder import StateHolder  # noqa: E402
from quickapp.dial_core_services.dial_file_service import DialFileService  # noqa: E402
from quickapp.dial_core_services.project_files import ProjectFilesClient  # noqa: E402
from quickapp.dial_core_services.storage._routed_file_storage import RoutedFileStorage  # noqa: E402
from quickapp.dial_core_services.storage._v1_file_storage import V1FileStorage  # noqa: E402
from quickapp.dial_core_services.storage.project_file_storage import ProjectFileStorage  # noqa: E402
from quickapp.shared.config_resolvers.file_loading_size_limit_resolver import (  # noqa: E402
    FileLoadingSizeLimitResolver,
)
from quickapp.shared.external_fetch.external_url_fetcher import ExternalUrlFetcher  # noqa: E402
from quickapp.shared.file_transfer._file_argument_transformer import _FileArgumentTransformer  # noqa: E402
from quickapp.shared.file_transfer._file_loader_service import FileLoaderService  # noqa: E402
from render import OUT  # noqa: E402
from tracer import Tracer  # noqa: E402

BASE_URL = "http://test-dial"
PROJECT = ProjectContext(url="projects/b/My Project")
FILE_URL = f"{BASE_URL}/v2/projects/b/My%20Project/files/context/notes.md"


def _transformer(project: ProjectContext | None) -> _FileArgumentTransformer:
    dial = AsyncDial(base_url=BASE_URL, api_key="per-request", max_retries=0)
    size_limit = MagicMock(spec=FileLoadingSizeLimitResolver)
    size_limit.resolve.return_value = 1024 * 1024
    storage = RoutedFileStorage(
        V1FileStorage(dial, size_limit),
        ProjectFileStorage(ProjectFilesClient(dial), size_limit, project),
        project,
    )
    state = StateHolder()
    settings = MagicMock(spec=DialSettings)
    settings.url = BASE_URL
    loader = FileLoaderService(
        dial_file_service=DialFileService(dial_client=dial, storage=storage, state_holder=state),
        external_fetcher=MagicMock(spec=ExternalUrlFetcher),
        state_holder=state,
        dial_settings=settings,
        file_sources=[],
    )
    return _FileArgumentTransformer(loader)


@pytest.mark.asyncio
async def test_trace_file_text_in_project(httpx_mock):
    httpx_mock.add_response(method="GET", url=FILE_URL, content=b"hello", headers={"etag": "e"})
    transformer = _transformer(PROJECT)

    with Tracer() as tracer:
        result = await transformer.transform(
            {"path": "file:text::projects/b/My Project/files/context/notes.md"}
        )

    assert result == {"path": "hello"}
    tracer.trace.save(OUT / "in_project.json")


@pytest.mark.asyncio
async def test_trace_file_text_without_project(httpx_mock):
    metadata = {
        "name": "notes.md", "parentPath": "bucket", "bucket": "bucket", "url": "files/bucket/notes.md",
        "nodeType": "ITEM", "resourceType": "FILE", "contentLength": 5, "contentType": "text/markdown",
    }
    httpx_mock.add_response(
        method="GET", url=f"{BASE_URL}/v1/metadata/files/bucket/notes.md", json=metadata, headers={"etag": "e"}
    )
    httpx_mock.add_response(
        method="GET", url=f"{BASE_URL}/v1/files/bucket/notes.md", content=b"hello", headers={"etag": "e"}
    )
    transformer = _transformer(None)

    with Tracer() as tracer:
        result = await transformer.transform({"path": "file:text::files/bucket/notes.md"})

    assert result == {"path": "hello"}
    tracer.trace.save(OUT / "no_project.json")
