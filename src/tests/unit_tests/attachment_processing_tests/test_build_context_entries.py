from types import SimpleNamespace

import pytest
from aidial_sdk.chat_completion import Attachment, CustomContent, Message, Role

from quickapp.attachment_processing._context_entries import (
    ContextEntry,
    ContextEntryStatus,
    build_context_entries_async,
)
from quickapp.attachment_processing._expanded_context_file_urls import ExpandedContextFileUrls
from quickapp.common.abstract.folder_listing_provider import (
    ExpandedFolderEntry,
    FolderListingProvider,
)
from quickapp.common.folder_context_urls import FOLDER_METADATA_MIME
from quickapp.config.context import (
    Context,
    FileContextConfig,
    FolderContextConfig,
    UserDefinedContextConfig,
)
from quickapp.core.agent import OrchestratorCapabilities
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._attachment_acceptance import (
    _AttachmentAcceptance,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._gating import (
    should_enable_get_content_tool,
)
from tests.unit_tests.attachment_processing_tests._folder_context_helpers import (
    build_context_entries_for_test,
    empty_expanded_context_file_urls,
)


def _caps(input_attachment_types: list[str] | None) -> OrchestratorCapabilities:
    return OrchestratorCapabilities(
        deployment=SimpleNamespace(  # type: ignore[arg-type]
            id="gpt-4", input_attachment_types=input_attachment_types
        ),
    )


def _acceptance(
    input_attachment_types: list[str] | None,
    app_accepted_types: list[str] | None = None,
) -> _AttachmentAcceptance:
    return _AttachmentAcceptance(_caps(input_attachment_types), accepted_types=app_accepted_types)


class TestBuildContextEntries:
    @pytest.mark.asyncio
    async def test_empty_contexts_returns_empty(self):
        contexts: list[Context] = []
        urls, entries = await build_context_entries_for_test(contexts, {})
        assert urls == set()
        assert entries == []

    @pytest.mark.asyncio
    async def test_non_file_contexts_skipped(self):
        contexts: list[Context] = [UserDefinedContextConfig(content="some text")]
        urls, entries = await build_context_entries_for_test(contexts, {})
        assert urls == set()
        assert entries == []

    @pytest.mark.asyncio
    async def test_mixed_context_types_only_file_included(self):
        contexts: list[Context] = [
            UserDefinedContextConfig(content="text"),
            FileContextConfig(url="files/bucket/a.pdf"),
            UserDefinedContextConfig(content="more text"),
        ]
        urls, entries = await build_context_entries_for_test(contexts, {})
        assert urls == {"files/bucket/a.pdf"}
        assert len(entries) == 1
        assert entries[0].url == "files/bucket/a.pdf"

    @pytest.mark.asyncio
    async def test_new_entry_when_not_seen(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/data.pdf")]
        urls, entries = await build_context_entries_for_test(contexts, {})
        assert entries[0].status == ContextEntryStatus.new
        assert entries[0].title == "data.pdf"
        assert entries[0].type == "application/pdf"
        assert entries[0].url == "files/bucket/data.pdf"

    @pytest.mark.asyncio
    async def test_unchanged_entry_has_no_status(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/data.pdf")]
        seen = {
            "files/bucket/data.pdf": ContextEntry(
                title="data.pdf", url="files/bucket/data.pdf", type="application/pdf"
            )
        }
        _, entries = await build_context_entries_for_test(contexts, seen)
        assert entries[0].status is None

    @pytest.mark.asyncio
    async def test_updated_when_description_changes(self):
        contexts: list[Context] = [
            FileContextConfig(url="files/bucket/data.pdf", description="V2 description")
        ]
        seen = {
            "files/bucket/data.pdf": ContextEntry(
                title="data.pdf",
                url="files/bucket/data.pdf",
                type="application/pdf",
                description="V1 description",
            )
        }
        _, entries = await build_context_entries_for_test(contexts, seen)
        assert entries[0].status == ContextEntryStatus.updated
        assert entries[0].description == "V2 description"

    @pytest.mark.asyncio
    async def test_updated_when_type_changes(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/data.json")]
        seen = {
            "files/bucket/data.json": ContextEntry(
                title="data.json",
                url="files/bucket/data.json",
                type="text/plain",  # wrong type from before
            )
        }
        _, entries = await build_context_entries_for_test(contexts, seen)
        assert entries[0].status == ContextEntryStatus.updated

    @pytest.mark.asyncio
    async def test_removed_entry_for_missing_url(self):
        contexts: list[Context] = []
        seen = {
            "files/bucket/old.pdf": ContextEntry(
                title="old.pdf",
                url="files/bucket/old.pdf",
                type="application/pdf",
                description="old desc",
            )
        }
        urls, entries = await build_context_entries_for_test(contexts, seen)
        assert urls == set()
        assert len(entries) == 1
        assert entries[0].status == ContextEntryStatus.removed
        assert entries[0].url == "files/bucket/old.pdf"
        assert entries[0].title == "old.pdf"
        assert entries[0].description == "old desc"

    @pytest.mark.asyncio
    async def test_duplicate_urls_deduplicated(self):
        contexts: list[Context] = [
            FileContextConfig(url="files/bucket/a.pdf"),
            FileContextConfig(url="files/bucket/a.pdf"),
        ]
        urls, entries = await build_context_entries_for_test(contexts, {})
        assert urls == {"files/bucket/a.pdf"}
        assert len(entries) == 1

    @pytest.mark.asyncio
    async def test_mime_type_guessed_from_filename(self):
        contexts: list[Context] = [
            FileContextConfig(url="files/bucket/report.pdf"),
            FileContextConfig(url="files/bucket/image.png"),
        ]
        _, entries = await build_context_entries_for_test(contexts, {})
        assert entries[0].type == "application/pdf"
        assert entries[1].type == "image/png"

    @pytest.mark.asyncio
    async def test_unknown_extension_gives_empty_type(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/data.xyz123")]
        _, entries = await build_context_entries_for_test(contexts, {})
        assert entries[0].type == ""

    @pytest.mark.asyncio
    async def test_title_extracted_from_url(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/subdir/report.pdf")]
        _, entries = await build_context_entries_for_test(contexts, {})
        assert entries[0].title == "report.pdf"

    @pytest.mark.asyncio
    async def test_description_none_when_not_set(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.pdf")]
        _, entries = await build_context_entries_for_test(contexts, {})
        assert entries[0].description is None

    @pytest.mark.asyncio
    async def test_description_preserved_when_set(self):
        contexts: list[Context] = [
            FileContextConfig(url="files/bucket/a.pdf", description="Reference data")
        ]
        _, entries = await build_context_entries_for_test(contexts, {})
        assert entries[0].description == "Reference data"

    @pytest.mark.asyncio
    async def test_mixed_new_unchanged_and_removed(self):
        contexts: list[Context] = [
            FileContextConfig(url="files/bucket/kept.pdf"),
            FileContextConfig(url="files/bucket/new.pdf"),
        ]
        seen = {
            "files/bucket/kept.pdf": ContextEntry(
                title="kept.pdf", url="files/bucket/kept.pdf", type="application/pdf"
            ),
            "files/bucket/gone.txt": ContextEntry(
                title="gone.txt", url="files/bucket/gone.txt", type="text/plain"
            ),
        }
        urls, entries = await build_context_entries_for_test(contexts, seen)
        assert urls == {"files/bucket/kept.pdf", "files/bucket/new.pdf"}

        by_url = {e.url: e for e in entries}
        assert by_url["files/bucket/kept.pdf"].status is None
        assert by_url["files/bucket/new.pdf"].status == ContextEntryStatus.new
        assert by_url["files/bucket/gone.txt"].status == ContextEntryStatus.removed


class TestShouldGetContentTool:
    def test_true_when_pdf_context_and_deployment_accepts_pdf(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.pdf")]
        caps = _caps(["application/pdf"])
        assert (
            should_enable_get_content_tool(contexts, [], caps, _acceptance(["application/pdf"]))
            is True
        )

    def test_true_when_non_pdf_inferred_and_deployment_accepts_that_mime(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/readme.txt")]
        caps = _caps(["text/plain"])
        assert (
            should_enable_get_content_tool(contexts, [], caps, _acceptance(["text/plain"])) is True
        )

    def test_false_when_inferred_mime_not_accepted_by_deployment(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/readme.txt")]
        caps = _caps(["application/pdf"])
        assert (
            should_enable_get_content_tool(contexts, [], caps, _acceptance(["application/pdf"]))
            is False
        )

    def test_false_when_deployment_excludes_file_mime(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.pdf")]
        caps = _caps(["image/*"])
        assert should_enable_get_content_tool(contexts, [], caps, _acceptance(["image/*"])) is False

    def test_false_when_input_attachment_types_none(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.pdf")]
        caps = _caps(None)
        assert should_enable_get_content_tool(contexts, [], caps, _acceptance(None)) is False

    def test_false_when_input_attachment_types_empty(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.pdf")]
        caps = _caps([])
        assert should_enable_get_content_tool(contexts, [], caps, _acceptance([])) is False

    def test_true_when_external_fetch_enabled_and_no_request_visible_files(self):
        # No admin contexts, no user attachments — the url may still arrive via the
        # system prompt, a skill, or a tool result, so the tool must be offered.
        caps = _caps(["application/pdf"])
        assert (
            should_enable_get_content_tool(
                [], [], caps, _acceptance(["application/pdf"]), external_fetch_enabled=True
            )
            is True
        )

    def test_false_when_external_fetch_enabled_but_deployment_accepts_no_attachments(self):
        # External fetch on, but the orchestrator accepts no input attachments → the
        # tool could deliver nothing, so it stays unregistered.
        assert (
            should_enable_get_content_tool(
                [], [], _caps(None), _acceptance(None), external_fetch_enabled=True
            )
            is False
        )
        assert (
            should_enable_get_content_tool(
                [], [], _caps([]), _acceptance([]), external_fetch_enabled=True
            )
            is False
        )

    def test_false_when_external_fetch_disabled_and_no_request_visible_files(self):
        assert (
            should_enable_get_content_tool(
                [],
                [],
                _caps(["application/pdf"]),
                _acceptance(["application/pdf"]),
                external_fetch_enabled=False,
            )
            is False
        )

    def test_true_when_app_accepted_types_narrows_but_still_matches(self):
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.png")]
        assert (
            should_enable_get_content_tool(
                contexts, [], _caps(["*/*"]), _acceptance(["*/*"], app_accepted_types=["image/*"])
            )
            is True
        )

    def test_false_when_app_accepted_types_excludes_mime_deployment_wildcard_allows(self):
        # Deployment declares "*/*" (accepts anything), but the app narrows to images
        # only — a PDF must not slip through the deployment's catch-all wildcard.
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.pdf")]
        assert (
            should_enable_get_content_tool(
                contexts, [], _caps(["*/*"]), _acceptance(["*/*"], app_accepted_types=["image/*"])
            )
            is False
        )

    def test_false_when_app_accepted_types_set_but_deployment_excludes_mime(self):
        # The app list alone would allow it, but the deployment's declared list is
        # the hard cap the app can only narrow, never widen.
        contexts: list[Context] = [FileContextConfig(url="files/bucket/a.png")]
        assert (
            should_enable_get_content_tool(
                contexts,
                [],
                _caps(["application/pdf"]),
                _acceptance(["application/pdf"], app_accepted_types=["image/*"]),
            )
            is False
        )

    def test_true_when_skill_file_only_and_mime_accepted(self):
        assert (
            should_enable_get_content_tool(
                [],
                [],
                _caps(["text/plain"]),
                _acceptance(["text/plain"]),
                external_fetch_enabled=False,
                skill_file_paths=["guide.txt"],
            )
            is True
        )

    def test_false_when_skill_file_only_and_mime_not_accepted(self):
        assert (
            should_enable_get_content_tool(
                [],
                [],
                _caps(["application/pdf"]),
                _acceptance(["application/pdf"]),
                external_fetch_enabled=False,
                skill_file_paths=["guide.txt"],
            )
            is False
        )

    def test_false_when_skill_file_only_and_deployment_accepts_no_attachments(self):
        assert (
            should_enable_get_content_tool(
                [],
                [],
                _caps(None),
                _acceptance(None),
                external_fetch_enabled=False,
                skill_file_paths=["guide.txt"],
            )
            is False
        )


class TestGetContentEligibility:
    def test_enable_get_content_when_user_attachment_supported(self):
        contexts: list[Context] = []
        messages = [
            Message(
                role=Role.USER,
                content="use this",
                custom_content=CustomContent(
                    attachments=[
                        Attachment(
                            title="report.pdf",
                            url="files/bucket/user-report.pdf",
                            type="application/pdf",
                        )
                    ]
                ),
            )
        ]
        assert (
            should_enable_get_content_tool(
                contexts=contexts,
                messages=messages,
                orchestrator_capabilities=_caps(["application/pdf"]),
                attachment_acceptance=_acceptance(["application/pdf"]),
            )
            is True
        )


class _FakeFolderListing(FolderListingProvider):
    def __init__(self, entries: list[ExpandedFolderEntry]) -> None:
        self._entries = entries

    async def list_folder_entries(
        self, files_folder_url: str, *, max_depth: int
    ) -> list[ExpandedFolderEntry]:
        return self._entries


class TestBuildContextEntriesAsync:
    @pytest.mark.asyncio
    async def test_expands_folder_with_files_and_subfolders(self):
        contexts: list[Context] = [
            FolderContextConfig(
                url="metadata/files/bucket/shared-docs/",
                description="Shared docs",
            )
        ]
        listing = _FakeFolderListing(
            [
                ExpandedFolderEntry(url="files/bucket/shared-docs/sub/", is_folder=True),
                ExpandedFolderEntry(url="files/bucket/shared-docs/a.pdf", is_folder=False),
            ]
        )
        holder = ExpandedContextFileUrls()
        urls, entries = await build_context_entries_async(contexts, {}, listing, holder)

        assert urls == {
            "metadata/files/bucket/shared-docs/",
            "files/bucket/shared-docs/sub/",
            "files/bucket/shared-docs/a.pdf",
        }
        assert holder.urls == {"files/bucket/shared-docs/a.pdf"}
        by_url = {e.url: e for e in entries}
        assert by_url["metadata/files/bucket/shared-docs/"].type == FOLDER_METADATA_MIME
        assert by_url["metadata/files/bucket/shared-docs/"].description == "Shared docs"
        assert by_url["files/bucket/shared-docs/sub/"].type == FOLDER_METADATA_MIME
        assert by_url["files/bucket/shared-docs/a.pdf"].type == "application/pdf"

    @pytest.mark.asyncio
    async def test_new_file_in_folder_gets_new_status(self):
        contexts: list[Context] = [
            FolderContextConfig(url="metadata/files/bucket/docs/"),
        ]
        listing = _FakeFolderListing(
            [ExpandedFolderEntry(url="files/bucket/docs/new.pdf", is_folder=False)]
        )
        seen = {
            "metadata/files/bucket/docs/": ContextEntry(
                title="docs",
                url="metadata/files/bucket/docs/",
                type=FOLDER_METADATA_MIME,
            )
        }
        holder = empty_expanded_context_file_urls()
        _, entries = await build_context_entries_async(contexts, seen, listing, holder)
        by_url = {e.url: e for e in entries}
        assert by_url["files/bucket/docs/new.pdf"].status == ContextEntryStatus.new
