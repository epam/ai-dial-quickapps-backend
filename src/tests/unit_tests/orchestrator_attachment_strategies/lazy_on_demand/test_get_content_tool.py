"""Happy-path coverage for ``_GetContentTool._run_in_stage_async``.

Covers DIAL passthrough and the explicit-call external-promotion branch: an
external url is downloaded and promoted to a durable DIAL file, the emitted
attachment carries the promoted DIAL url while the tool-result text echoes the
original url the model passed. There is no in-app url allow-set — DIAL Core
authorizes ``files/`` fetches and the external-fetch policy authorizes ``http(s)``.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aidial_sdk.chat_completion import Attachment, CustomContent, Message, Role

from quickapp.common.dial_settings import DialSettings
from quickapp.common.exceptions import InvalidToolCallParameterException, ToolErrorException
from quickapp.common.file_reference_pattern import to_file_url_reference
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.project_context import ProjectContext
from quickapp.core.agent import OrchestratorCapabilities
from quickapp.dial_core_services.dial_file_promoter import DialFilePromoter
from quickapp.dial_core_services.dial_file_service import DialFileService
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._attachment_acceptance import (
    _AttachmentAcceptance,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._attachment_materializer import (
    _AttachmentMaterializer,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._get_content_tool import (
    _GetContentTool,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._get_content_tool_response import (
    GetContentStatus,
    GetContentToolResponse,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._tool_configs import (
    GET_CONTENT_TOOL_CONFIG,
)
from quickapp.shared.home_path.home_path_resolver import HomePathResolver


def _file_meta(url: str, name: str, content_type: str) -> SimpleNamespace:
    return SimpleNamespace(url=url, name=name, content_type=content_type)


def _user_msg_with(attachment: Attachment) -> Message:
    return Message(
        role=Role.USER,
        content="hi",
        custom_content=CustomContent(attachments=[attachment]),
    )


def _make_home_resolver(home: str = "files/bucket/appdata/app/home/") -> MagicMock:
    resolver = MagicMock(spec=HomePathResolver)
    resolver.resolve_appdata_url = AsyncMock(
        side_effect=lambda path, parameter_name="path": f"{home}{path}"
    )
    return resolver


def _make_tool(
    input_attachment_types: list[str],
    messages: list[Message] | None = None,
    promoter: DialFilePromoter | None = None,
    home_resolver: MagicMock | None = None,
    project: ProjectContext | None = None,
    dial_file_service: MagicMock | None = None,
) -> _GetContentTool:
    caps = OrchestratorCapabilities(
        deployment=SimpleNamespace(  # type: ignore[arg-type]
            id="test-orchestrator", input_attachment_types=input_attachment_types
        )
    )
    acceptance = _AttachmentAcceptance(caps)
    messages_mixin = MagicMock(spec=MessagesMixin)
    messages_mixin.messages = messages or []
    settings = MagicMock(spec=DialSettings)
    settings.url = "https://dial.local"
    if promoter is None:
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock()
    materializer = _AttachmentMaterializer(
        dial_promoter=promoter,
        dial_settings=settings,
    )
    return _GetContentTool(
        stage_wrapper_builder=MagicMock(),
        tool_config=GET_CONTENT_TOOL_CONFIG,
        perf_timer=MagicMock(),
        attachment_acceptance=acceptance,
        messages_mixin=messages_mixin,
        deferred_stage_close_registry=MagicMock(),
        materializer=materializer,
        home_resolver=home_resolver or _make_home_resolver(),
        dial_file_service=dial_file_service or MagicMock(spec=DialFileService),
        project=project,
    )


class TestGetContentTool:
    @pytest.mark.asyncio
    async def test_dial_user_attachment_passthrough(self):
        attachment = Attachment(title="a.pdf", url="files/bucket/a.pdf", type="application/pdf")
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock()
        tool = _make_tool(
            ["application/pdf"], messages=[_user_msg_with(attachment)], promoter=promoter
        )

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="files/bucket/a.pdf"
        )

        promoter.promote.assert_not_awaited()
        assert result.attachments is not None
        assert result.attachments[0].url == "files/bucket/a.pdf"
        assert result.attachments[0].type == "application/pdf"
        assert result.content_type == "text/plain"
        assert 'Loaded file "a.pdf"' in result.content
        payload = GetContentToolResponse.from_state(result.state)
        assert payload is not None
        assert payload.status == GetContentStatus.SUCCESS
        assert payload.attachment_url == to_file_url_reference("files/bucket/a.pdf")

    @pytest.mark.asyncio
    async def test_external_user_attachment_is_promoted(self):
        attachment = Attachment(
            title="report.pdf", url="https://example.com/report.pdf", type="application/pdf"
        )
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock(
            return_value=_file_meta("files/bucket/report.pdf", "report.pdf", "application/pdf")
        )
        tool = _make_tool(
            ["application/pdf"],
            messages=[_user_msg_with(attachment)],
            promoter=promoter,
        )

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="https://example.com/report.pdf"
        )

        promoter.promote.assert_awaited_once_with(
            "https://example.com/report.pdf", parameter_name="attachment_url"
        )
        # the emitted attachment carries the promoted DIAL url for the adapter
        assert result.attachments is not None
        assert result.attachments[0].url == "files/bucket/report.pdf"
        assert result.attachments[0].type == "application/pdf"
        # the tool-result text echoes the original url the model passed
        payload = GetContentToolResponse.from_state(result.state)
        assert payload is not None
        assert payload.status == GetContentStatus.SUCCESS
        assert payload.attachment_url == to_file_url_reference("https://example.com/report.pdf")

    @pytest.mark.asyncio
    async def test_external_url_absent_from_contexts_and_messages_is_promoted(self):
        # No admin context, no user attachment — the url arrives only as the tool
        # argument (e.g. pasted in message text). It is still promoted; the
        # external-fetch policy is the gate, not an in-app allow-set.
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock(
            return_value=_file_meta("files/bucket/pasted.pdf", "pasted.pdf", "application/pdf")
        )
        tool = _make_tool(["application/pdf"], promoter=promoter)

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="https://example.com/pasted.pdf"
        )

        promoter.promote.assert_awaited_once()
        assert result.attachments is not None
        assert result.attachments[0].url == "files/bucket/pasted.pdf"
        payload = GetContentToolResponse.from_state(result.state)
        assert payload is not None
        assert payload.status == GetContentStatus.SUCCESS
        assert payload.attachment_url == to_file_url_reference("https://example.com/pasted.pdf")

    @pytest.mark.asyncio
    async def test_dial_url_absent_from_config_is_built_with_inferred_mime(self):
        # A DIAL files/ url that is neither a configured context nor a user
        # attachment is accepted; MIME/title are inferred and DIAL Core authorizes
        # the fetch. No promotion happens for DIAL urls.
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock()
        tool = _make_tool(["application/pdf"], promoter=promoter)

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="files/bucket/orphan.pdf"
        )

        promoter.promote.assert_not_awaited()
        assert result.attachments is not None
        assert result.attachments[0].url == "files/bucket/orphan.pdf"
        assert result.attachments[0].type == "application/pdf"
        payload = GetContentToolResponse.from_state(result.state)
        assert payload is not None
        assert payload.status == GetContentStatus.SUCCESS
        assert payload.attachment_url == to_file_url_reference("files/bucket/orphan.pdf")
        assert payload.title == "orphan.pdf"

    @pytest.mark.asyncio
    async def test_external_promotion_rejected_when_mime_not_accepted(self):
        attachment = Attachment(
            title="data", url="https://example.com/data.pdf", type="application/pdf"
        )
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock(
            return_value=_file_meta("files/bucket/data.bin", "data.bin", "application/zip")
        )
        tool = _make_tool(
            ["application/pdf"], messages=[_user_msg_with(attachment)], promoter=promoter
        )

        with pytest.raises(ToolErrorException) as excinfo:
            await tool._run_in_stage_async(
                stage_wrapper=None, attachment_url="https://example.com/data.pdf"
            )

        assert "Orchestrator deployment does not accept this file type." in (
            excinfo.value.error_message
        )

    @pytest.mark.asyncio
    async def test_home_relative_path_is_resolved_under_agent_home(self):
        # A schemeless reference (the agent-home-relative convention the file tools
        # speak) resolves under the agent home: the attachment carries the resolved
        # files/ url while the payload echoes the reference as passed. No promotion.
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock()
        home_resolver = _make_home_resolver("files/bucket/appdata/app/home/")
        tool = _make_tool(["image/*"], promoter=promoter, home_resolver=home_resolver)

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="reports/img.png"
        )

        promoter.promote.assert_not_awaited()
        home_resolver.resolve_appdata_url.assert_awaited_once_with(
            "reports/img.png", parameter_name="attachment_url"
        )
        assert result.attachments is not None
        assert result.attachments[0].url == "files/bucket/appdata/app/home/reports/img.png"
        assert result.attachments[0].type == "image/png"
        payload = GetContentToolResponse.from_state(result.state)
        assert payload is not None
        assert payload.status == GetContentStatus.SUCCESS
        assert payload.attachment_url == to_file_url_reference("reports/img.png")
        assert payload.title == "img.png"

    @pytest.mark.asyncio
    async def test_home_relative_resolution_failure_is_reported(self):
        home_resolver = MagicMock(spec=HomePathResolver)
        home_resolver.resolve_appdata_url = AsyncMock(
            side_effect=InvalidToolCallParameterException(
                "path", "appdata namespace is not available"
            )
        )
        tool = _make_tool(["image/*"], home_resolver=home_resolver)

        with pytest.raises(ToolErrorException) as excinfo:
            await tool._run_in_stage_async(stage_wrapper=None, attachment_url="reports/img.png")

        assert "appdata namespace is not available" in excinfo.value.error_message

    @pytest.mark.asyncio
    async def test_traversal_reference_is_unsupported_before_resolution(self):
        # '..' segments fail the appdir-relative grammar at classification, so the
        # resolver is never consulted.
        home_resolver = _make_home_resolver()
        tool = _make_tool(["image/*"], home_resolver=home_resolver)

        with pytest.raises(ToolErrorException) as excinfo:
            await tool._run_in_stage_async(stage_wrapper=None, attachment_url="../escape.png")

        home_resolver.resolve_appdata_url.assert_not_awaited()
        assert "Unsupported file reference." in excinfo.value.error_message

    @pytest.mark.asyncio
    async def test_home_relative_path_rejected_when_mime_not_accepted(self):
        tool = _make_tool(["image/*"])

        with pytest.raises(ToolErrorException) as excinfo:
            await tool._run_in_stage_async(stage_wrapper=None, attachment_url="archives/data.zip")

        assert "Orchestrator deployment does not accept this file type." in (
            excinfo.value.error_message
        )


_PROJECT = ProjectContext(url="projects/b/My P")


class TestProjectUrls:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "url", ["projects/b/My%20P/files/context/a.pdf", "projects/b/My P/files/context/a.pdf"]
    )
    async def test_current_project_url_passes_through_canonical(self, url: str):
        tool = _make_tool(["application/pdf"], project=_PROJECT)

        result = await tool._run_in_stage_async(stage_wrapper=None, attachment_url=url)

        assert result.attachments is not None
        assert result.attachments[0].url == "projects/b/My%20P/files/context/a.pdf"
        assert result.attachments[0].type == "application/pdf"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("project", [_PROJECT, None])
    async def test_other_project_url_rejected(self, project: ProjectContext | None):
        tool = _make_tool(["application/pdf"], project=project)

        with pytest.raises(ToolErrorException) as excinfo:
            await tool._run_in_stage_async(
                stage_wrapper=None, attachment_url="projects/other/P/files/context/a.pdf"
            )

        assert "current project" in excinfo.value.error_message

    @pytest.mark.asyncio
    async def test_home_relative_path_resolves_to_the_canonical_project_url(self):
        home_resolver = _make_home_resolver("projects/b/My%20P/files/artifacts/")
        tool = _make_tool(["application/pdf"], home_resolver=home_resolver, project=_PROJECT)

        result = await tool._run_in_stage_async(stage_wrapper=None, attachment_url="my notes/a.pdf")

        assert result.attachments is not None
        assert result.attachments[0].url == "projects/b/My%20P/files/artifacts/my%20notes/a.pdf"

    @pytest.mark.asyncio
    async def test_user_attachment_matched_in_either_spelling(self):
        attachment = Attachment(
            title="Q1 report",
            url="projects/b/My%20P/files/context/Q1%20(draft).pdf",
            type="application/pdf",
        )
        tool = _make_tool(
            ["application/pdf"], messages=[_user_msg_with(attachment)], project=_PROJECT
        )

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="projects/b/My P/files/context/Q1 (draft).pdf"
        )

        assert result.attachments is not None
        assert result.attachments[0].title == "Q1 report"


class TestSkillUrls:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("project", [_PROJECT, None])
    async def test_skill_file_url_passes_through(self, project: ProjectContext | None):
        home_resolver = _make_home_resolver()
        tool = _make_tool(["application/pdf"], home_resolver=home_resolver, project=project)

        result = await tool._run_in_stage_async(
            stage_wrapper=None, attachment_url="skills/b/s/files/docs/a.pdf"
        )

        assert result.attachments is not None
        assert result.attachments[0].url == "skills/b/s/files/docs/a.pdf"
        assert result.attachments[0].type == "application/pdf"
        home_resolver.resolve_appdata_url.assert_not_called()

    @pytest.mark.asyncio
    async def test_skill_path_with_dot_segments_is_unsupported(self):
        tool = _make_tool(["application/pdf"])

        with pytest.raises(ToolErrorException):
            await tool._run_in_stage_async(
                stage_wrapper=None, attachment_url="skills/b/s/files/../../files/b/a.pdf"
            )


class TestAccessCheck:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("reference", "checked_url"),
        [
            ("files/bucket/orphan.pdf", "files/bucket/orphan.pdf"),
            ("reports/a.pdf", "files/bucket/appdata/app/home/reports/a.pdf"),
            ("files/bucket/my report.pdf", "files/bucket/my%20report.pdf"),
            ("files/bucket/my%20report.pdf", "files/bucket/my%20report.pdf"),
            ("projects/b/My P/files/context/a.pdf", "projects/b/My%20P/files/context/a.pdf"),
            ("skills/b/s/files/docs/a.pdf", "skills/b/s/files/docs/a.pdf"),
        ],
    )
    async def test_unattached_file_is_checked(self, reference: str, checked_url: str):
        service = MagicMock(spec=DialFileService)
        tool = _make_tool(["application/pdf"], project=_PROJECT, dial_file_service=service)

        result = await tool._run_in_stage_async(stage_wrapper=None, attachment_url=reference)

        service.get_metadata.assert_awaited_once_with(checked_url)
        assert result.attachments is not None
        assert result.attachments[0].url == checked_url

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "reference",
        [
            "files/bucket/attached.pdf",
            "https://example.com/a.pdf",
        ],
    )
    async def test_other_references_are_not_checked(self, reference: str):
        attachment = Attachment(url="files/bucket/attached.pdf", type="application/pdf")
        promoter = MagicMock(spec=DialFilePromoter)
        promoter.promote = AsyncMock(
            return_value=_file_meta("files/bucket/a.pdf", "a.pdf", "application/pdf")
        )
        service = MagicMock(spec=DialFileService)
        tool = _make_tool(
            ["application/pdf"],
            messages=[_user_msg_with(attachment)],
            promoter=promoter,
            project=_PROJECT,
            dial_file_service=service,
        )

        result = await tool._run_in_stage_async(stage_wrapper=None, attachment_url=reference)

        assert result.attachments
        service.get_metadata.assert_not_awaited()
