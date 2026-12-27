import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from aidial_client import AsyncDial, DialException
from aidial_client.types.metadata import FileMetadata
from pytest_httpx import HTTPXMock

from quickapp.common.dial_settings import DialSettings
from quickapp.common.exceptions import InvalidToolCallParameterException
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.common.state_holder import StateHolder
from quickapp.config.tools.mcp import MCPTool
from quickapp.dial_core_services._resource_consent_recovery import ResourceConsentRecovery
from quickapp.dial_core_services.attachment_service import AttachmentService
from quickapp.dial_core_services.client_channel_questions import ClientChannelQuestions
from quickapp.dial_core_services.client_channel_result import ClientChannelResult
from quickapp.dial_core_services.client_channel_service import ClientChannelService
from quickapp.dial_core_services.dial_file_service import DialFileService
from quickapp.dial_core_services.recovering_http_client import recovering_dial_http_client
from quickapp.dial_core_services.storage._v1_file_storage import V1FileStorage
from quickapp.mcp_tooling._mcp_stage_wrapper import _MCPStageWrapper
from quickapp.mcp_tooling._mcp_tool import _MCPTool
from quickapp.mcp_tooling._mcp_toolset_client import _MCPToolsetClient
from quickapp.shared.file_transfer._file_argument_transformer import _FileArgumentTransformer
from quickapp.shared.file_transfer._file_loader_service import FileLoaderService
from tests.unit_tests.common.common import noop_timeout_resolver

DIAL_URL = "https://dial.example.com"


def _make_tool(
    input_schema: dict | None = None,
    dial_toolset_id: str | None = None,
) -> tuple[_MCPTool, MagicMock, MagicMock]:
    """Create an _MCPTool with mocked dependencies.

    Returns the tool, the mocked DialFileService (for permission-grant
    assertions), and the mocked FileLoaderService (for load assertions).
    """
    tool = SimpleNamespace(
        name="test_tool",
        description="Test tool",
        inputSchema=input_schema or {},
    )
    tool_config = MagicMock(spec=MCPTool)
    tool_config.attachment = MagicMock()
    tool_config.attachment.supported_types = []
    toolset_client = MagicMock(spec=_MCPToolsetClient)
    stage_wrapper_builder = MagicMock()
    stage_wrapper_builder.build.return_value = MagicMock(spec=_MCPStageWrapper)
    state_holder = StateHolder()
    attachment_service = MagicMock(spec=AttachmentService)
    perf_timer = PerformanceTimer()
    file_service = MagicMock(spec=DialFileService)
    file_service.grant_permissions_to_files = AsyncMock()

    file_loader = MagicMock(spec=FileLoaderService)
    file_loader.load = AsyncMock()
    file_transformer = _FileArgumentTransformer(file_service=file_loader)

    dial_settings = MagicMock(spec=DialSettings)
    dial_settings.url = DIAL_URL

    mcp_tool = _MCPTool(
        tool=tool,
        tool_config=tool_config,
        toolset_client=toolset_client,
        stage_wrapper_builder=stage_wrapper_builder,
        state_holder=state_holder,
        dial_attachment_service=attachment_service,
        perf_timer=perf_timer,
        file_service=file_service,
        dial_toolset_id=dial_toolset_id,
        signin_service=MagicMock(),
        timeout_resolver=noop_timeout_resolver(),
        dial_settings=dial_settings,
        argument_transformers=[file_transformer],
    )
    return mcp_tool, file_service, file_loader


class TestPreProcessParams:
    @pytest.mark.asyncio
    async def test_base64_prefix(self):
        tool, _, file_loader = _make_tool()
        raw = b"binary data"
        file_loader.load.return_value = raw

        result = await tool._pre_process_params(image="file:base64::files/photo.png")

        file_loader.load.assert_awaited_once_with("files/photo.png", parameter_name="image")
        assert result["image"] == base64.b64encode(raw).decode()

    @pytest.mark.asyncio
    async def test_text_prefix(self):
        tool, _, file_loader = _make_tool()
        file_loader.load.return_value = b"decoded text"

        result = await tool._pre_process_params(content="file:text::files/doc.txt")

        file_loader.load.assert_awaited_once_with("files/doc.txt", parameter_name="content")
        assert result["content"] == "decoded text"

    @pytest.mark.asyncio
    async def test_url_prefix_no_dial_url(self):
        tool, _, _ = _make_tool(input_schema={"properties": {"link": {"type": "string"}}})
        result = await tool._pre_process_params(link="file:url::https://example.com/data")
        assert result["link"] == "https://example.com/data"

    @pytest.mark.asyncio
    async def test_url_prefix_with_dial_url_true(self):
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": True}}},
            dial_toolset_id="my-toolset",
        )
        result = await tool._pre_process_params(doc_url="file:url::files/report.pdf")
        assert result["doc_url"] == "files/report.pdf"
        file_service.grant_permissions_to_files.assert_awaited_once_with(
            ["files/report.pdf"], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_url_prefix_with_dial_url_false(self):
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": False}}},
        )
        result = await tool._pre_process_params(doc_url="file:url::files/report.pdf")
        assert result["doc_url"] == "files/report.pdf"
        file_service.grant_permissions_to_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_missing_prefix_raises_exception(self):
        tool, _, _ = _make_tool()
        with pytest.raises(InvalidToolCallParameterException, match="Missing required file prefix"):
            await tool._pre_process_params(param="file:files/some.txt")

    @pytest.mark.asyncio
    async def test_non_string_values_skipped(self):
        tool, _, _ = _make_tool()
        result = await tool._pre_process_params(count=42, flag=True)
        assert result["count"] == 42
        assert result["flag"] is True

    @pytest.mark.asyncio
    async def test_no_file_pattern_kwargs_unchanged(self):
        tool, _, _ = _make_tool()
        result = await tool._pre_process_params(query="hello world")
        assert result["query"] == "hello world"

    @pytest.mark.asyncio
    async def test_case_insensitive_prefix(self):
        tool, _, file_loader = _make_tool()
        file_loader.load.return_value = b"encoded"

        result = await tool._pre_process_params(image="file:BASE64::files/photo.png")

        assert result["image"] == base64.b64encode(b"encoded").decode()

    @pytest.mark.asyncio
    async def test_dial_url_list_grants_permissions_for_all(self):
        tool, file_service, _ = _make_tool(
            input_schema={
                "properties": {
                    "doc_urls": {"type": "array", "items": {"type": "string"}, "dial_url": True}
                }
            },
            dial_toolset_id="my-toolset",
        )
        result = await tool._pre_process_params(
            doc_urls=[
                "file:url::files/report1.pdf",
                "file:url::files/report2.pdf",
            ]
        )
        assert result["doc_urls"] == ["files/report1.pdf", "files/report2.pdf"]
        file_service.grant_permissions_to_files.assert_awaited_once_with(
            ["files/report1.pdf", "files/report2.pdf"], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_dial_url_external_string_rejected_with_clear_message(self):
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": True}}},
            dial_toolset_id="my-toolset",
        )
        with pytest.raises(InvalidToolCallParameterException) as excinfo:
            await tool._pre_process_params(doc_url="file:url::https://example.com/external.pdf")
        message = str(excinfo.value)
        assert "external URL" in message
        assert "file:data::" in message or "file:base64::" in message or "file:text::" in message
        file_service.grant_permissions_to_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dial_url_unsupported_scheme_rejected(self):
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": True}}},
            dial_toolset_id="my-toolset",
        )
        with pytest.raises(InvalidToolCallParameterException) as excinfo:
            await tool._pre_process_params(doc_url="ftp://example.com/x")
        assert "unsupported URL" in str(excinfo.value)
        file_service.grant_permissions_to_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dial_url_home_relative_path_rejected(self):
        # A schemeless workspace-relative path is not resolvable to a shareable
        # DIAL file here; it must keep failing like any unsupported reference.
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": True}}},
            dial_toolset_id="my-toolset",
        )
        with pytest.raises(InvalidToolCallParameterException) as excinfo:
            await tool._pre_process_params(doc_url="reports/img.png")
        assert "unsupported URL" in str(excinfo.value)
        file_service.grant_permissions_to_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dial_url_project_file_is_shared(self):
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": True}}},
            dial_toolset_id="my-toolset",
        )
        await tool._pre_process_params(doc_url="projects/b/P/files/context/a.pdf")
        file_service.grant_permissions_to_files.assert_awaited_once_with(
            ["projects/b/P/files/context/a.pdf"], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_dial_url_list_with_one_external_rejects_whole_list(self):
        tool, file_service, _ = _make_tool(
            input_schema={
                "properties": {
                    "doc_urls": {"type": "array", "items": {"type": "string"}, "dial_url": True}
                }
            },
            dial_toolset_id="my-toolset",
        )
        with pytest.raises(InvalidToolCallParameterException):
            await tool._pre_process_params(
                doc_urls=["files/a.pdf", "https://external.example/b.pdf"]
            )
        file_service.grant_permissions_to_files.assert_not_awaited()


_SKILL_SCHEMA = {
    "properties": {
        "script_url": {"type": "string", "dial_url": True},
        "scripts": {"type": "array", "items": {"type": "string"}, "dial_url": True},
        "plain": {"type": "string"},
    }
}
_SKILL_FILE = "skills/b/data-cleanup/files/scripts/clean.py"
_SKILL_ROOT = "skills/b/data-cleanup"


class TestSkillFileUrls:
    @pytest.mark.asyncio
    async def test_skill_file_is_granted_on_the_skill_root(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        result = await tool._pre_process_params(script_url=f"file:url::{_SKILL_FILE}")

        assert result["script_url"] == _SKILL_FILE
        file_service.grant_permissions_to_files.assert_awaited_once_with(
            [_SKILL_ROOT], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_files_of_one_skill_cost_one_grant(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        await tool._pre_process_params(
            script_url=_SKILL_FILE,
            scripts=[_SKILL_FILE, "skills/b/data-cleanup/files/scripts/other.py"],
        )

        file_service.grant_permissions_to_files.assert_awaited_once_with(
            [_SKILL_ROOT], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_files_of_two_skills_are_granted_in_input_order(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        await tool._pre_process_params(scripts=["skills/b/two/files/a.py", _SKILL_FILE])

        file_service.grant_permissions_to_files.assert_awaited_once_with(
            ["skills/b/two", _SKILL_ROOT], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_skill_file_and_plain_dial_file_are_both_granted(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        await tool._pre_process_params(scripts=[_SKILL_FILE, "files/report.pdf"])

        file_service.grant_permissions_to_files.assert_awaited_once_with(
            [_SKILL_ROOT, "files/report.pdf"], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_same_plain_file_is_granted_once(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        await tool._pre_process_params(scripts=["files/a.pdf", "files/a.pdf"])

        file_service.grant_permissions_to_files.assert_awaited_once_with(
            ["files/a.pdf"], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_skill_file_without_toolset_id_fails_like_any_shared_file(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id=None)

        with pytest.raises(
            InvalidToolCallParameterException, match="dial_toolset_id is not configured"
        ):
            await tool._pre_process_params(script_url=_SKILL_FILE)
        file_service.grant_permissions_to_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_skill_file_in_parameter_without_dial_url_flag_is_not_granted(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        result = await tool._pre_process_params(plain=_SKILL_FILE)

        assert result["plain"] == _SKILL_FILE
        file_service.grant_permissions_to_files.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_dot_segments_do_not_borrow_a_skill_grant(self):
        tool, file_service, _ = _make_tool(_SKILL_SCHEMA, dial_toolset_id="my-toolset")

        with pytest.raises(InvalidToolCallParameterException, match="unsupported URL"):
            await tool._pre_process_params(script_url="skills/b/s/files/../../other/files/x")
        file_service.grant_permissions_to_files.assert_not_awaited()


def _make_tool_with_real_file_service(
    outcome: ClientChannelResult,
) -> tuple[_MCPTool, MagicMock, AsyncDial]:
    client_channel = MagicMock(spec=ClientChannelService)
    client_channel.ask = AsyncMock(
        side_effect=lambda _method, params_by_key: {key: outcome for key in params_by_key}
    )
    recovery = ResourceConsentRecovery(ClientChannelQuestions(), client_channel)
    http_client = recovering_dial_http_client(
        base_url=DIAL_URL,
        api_key="test-key",
        bearer_token=None,
        timeout=httpx.Timeout(10.0),
        recoveries=[recovery],
        transport=None,
    )
    dial_client = AsyncDial(
        base_url=DIAL_URL,
        api_key="test-key",
        max_retries=0,
        http_client=http_client,
    )
    state_holder = StateHolder()
    file_service = DialFileService(
        dial_client=dial_client,
        storage=V1FileStorage(dial_client, MagicMock()),
        state_holder=state_holder,
    )
    tool = SimpleNamespace(
        name="test_tool",
        description="Test tool",
        inputSchema={
            "properties": {"attachment_urls": {"type": "array", "dial_url": True}},
        },
    )
    tool_config = MagicMock(spec=MCPTool)
    tool_config.attachment = MagicMock()
    tool_config.attachment.supported_types = []
    stage_wrapper_builder = MagicMock()
    stage_wrapper_builder.build.return_value = MagicMock(spec=_MCPStageWrapper)
    dial_settings = MagicMock(spec=DialSettings)
    dial_settings.url = DIAL_URL
    mcp_tool = _MCPTool(
        tool=tool,
        tool_config=tool_config,
        toolset_client=MagicMock(spec=_MCPToolsetClient),
        stage_wrapper_builder=stage_wrapper_builder,
        state_holder=state_holder,
        dial_attachment_service=MagicMock(spec=AttachmentService),
        perf_timer=PerformanceTimer(),
        file_service=file_service,
        dial_toolset_id="my-toolset",
        signin_service=MagicMock(),
        timeout_resolver=noop_timeout_resolver(),
        dial_settings=dial_settings,
    )
    return mcp_tool, client_channel, dial_client


class TestDialUrlAccessCheck:
    @pytest.mark.asyncio
    async def test_checks_storage_urls_with_canonical_path_and_skips_skills(self):
        tool, file_service, _ = _make_tool(
            _SKILL_SCHEMA,
            dial_toolset_id="my-toolset",
        )

        await tool._pre_process_params(
            scripts=[
                _SKILL_FILE,
                "files/b/my report.pdf",
                "/projects/b/My P/files/context/a.pdf",
            ]
        )

        assert [call.args[0] for call in file_service.get_metadata.await_args_list] == [
            "files/b/my%20report.pdf",
            "projects/b/My%20P/files/context/a.pdf",
        ]
        file_service.grant_permissions_to_files.assert_awaited_once_with(
            [_SKILL_ROOT, "files/b/my report.pdf", "/projects/b/My P/files/context/a.pdf"],
            "my-toolset",
        )

    @pytest.mark.asyncio
    async def test_skips_metadata_check_when_already_cached_in_state(self):
        tool, file_service, _ = _make_tool(
            input_schema={"properties": {"doc_url": {"type": "string", "dial_url": True}}},
            dial_toolset_id="my-toolset",
        )
        tool._MCPTool__state_holder.store_file_data(
            "files/b/cached.pdf",
            b"data",
            metadata=FileMetadata.model_validate(
                {
                    "name": "cached.pdf",
                    "url": "files/b/cached.pdf",
                    "bucket": "b",
                    "nodeType": "ITEM",
                    "resourceType": "FILE",
                }
            ),
        )

        await tool._pre_process_params(doc_url="files/b/cached.pdf")

        file_service.get_metadata.assert_not_awaited()
        file_service.grant_permissions_to_files.assert_awaited_once_with(
            ["files/b/cached.pdf"], "my-toolset"
        )

    @pytest.mark.asyncio
    async def test_consent_recovery_runs_before_grant_and_grants_on_success(
        self, httpx_mock: HTTPXMock
    ):
        httpx_mock.add_response(
            method="GET",
            url=f"{DIAL_URL}/v1/metadata/files/user-bucket/secret.txt",
            status_code=403,
            json={
                "error": {
                    "code": "resource_consent_required",
                    "message": "Consent required",
                    "applications": ["applications/b/app"],
                }
            },
        )
        httpx_mock.add_response(
            method="GET",
            url=f"{DIAL_URL}/v1/metadata/files/user-bucket/secret.txt",
            status_code=200,
            json={
                "name": "secret.txt",
                "parentPath": None,
                "bucket": "user-bucket",
                "url": "files/user-bucket/secret.txt",
                "nodeType": "ITEM",
                "resourceType": "FILE",
                "contentLength": 12,
            },
        )
        httpx_mock.add_response(
            method="POST",
            url=f"{DIAL_URL}/v1/ops/resource/per-request-permissions/grant",
            status_code=200,
        )

        tool, client_channel, dial_client = _make_tool_with_real_file_service(
            ClientChannelResult.SUCCESS
        )
        try:
            result = await tool._pre_process_params(
                attachment_urls=["files/user-bucket/secret.txt"]
            )
        finally:
            await dial_client.aclose()

        assert result["attachment_urls"] == ["files/user-bucket/secret.txt"]
        client_channel.ask.assert_awaited_once_with(
            "resource/consent",
            {"applications/b/app": {"application": "applications/b/app"}},
        )
        requests = httpx_mock.get_requests()
        assert [r.method for r in requests] == ["GET", "GET", "POST"]
        assert "per-request-permissions/grant" in str(requests[2].url)

    @pytest.mark.asyncio
    async def test_denied_consent_aborts_before_grant(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="GET",
            url=f"{DIAL_URL}/v1/metadata/files/user-bucket/secret.txt",
            status_code=403,
            json={
                "error": {
                    "code": "resource_consent_required",
                    "message": "Consent required",
                    "applications": ["applications/b/app"],
                }
            },
        )

        tool, client_channel, dial_client = _make_tool_with_real_file_service(
            ClientChannelResult.DENIED
        )
        try:
            with pytest.raises(DialException):
                await tool._pre_process_params(attachment_urls=["files/user-bucket/secret.txt"])
        finally:
            await dial_client.aclose()

        client_channel.ask.assert_awaited_once()
        requests = httpx_mock.get_requests()
        assert len(requests) == 1
        assert requests[0].method == "GET"
