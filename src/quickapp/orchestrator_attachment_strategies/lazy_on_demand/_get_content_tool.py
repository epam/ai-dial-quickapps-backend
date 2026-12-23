"""Lazy-load a single attachment by url for the current turn.

External ``http(s)`` urls are promoted to a durable DIAL file via
``_AttachmentMaterializer``; DIAL ``files/`` urls (and, in a project chat, files of the
request's project) pass through; schemeless references
(the agent-home-relative convention spoken by the file tools, e.g.
``reports/img.png``) are resolved under the agent home via ``HomePathResolver``.
Authorization of the underlying fetch is enforced upstream — DIAL Core gates
``files/`` access by the caller's bucket permissions, and the external-fetch policy
gates ``http(s)``. A ``files/`` url that is not a chat attachment is probed first: Core
refuses the whole orchestrator call when one attachment is unreadable.
"""

import logging
from typing import Any

from aidial_client import DialException
from aidial_sdk.chat_completion import Attachment
from injector import AssistedBuilder, inject
from pydantic import BaseModel, ConfigDict

from quickapp.common import StagedBaseTool, ToolCallResult
from quickapp.common.abstract.base_tool_argument_transformer import ToolArgumentTransformer
from quickapp.common.attachment_processing_utils import (
    attachment_mime_type,
    inferred_mime_type_for_file_context_url,
    normalize_attachment_url_argument,
    user_attachments_from_messages,
)
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.exceptions import InvalidToolCallParameterException, ToolErrorException
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.common.project_context import (
    CURRENT_PROJECT_ONLY_MESSAGE,
    PROJECT_CONTEXT,
    current_project_url,
)
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.url_classification import (
    UrlScheme,
    is_dial_storage_path,
    skill_root_of_file_url,
)
from quickapp.common.utils import canonical_url
from quickapp.config.application import StageDisplayLevel
from quickapp.config.tools.internal import InternalTool
from quickapp.dial_core_services.dial_file_service import DialFileService
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._attachment_acceptance import (
    _AttachmentAcceptance,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._attachment_materializer import (
    _AttachmentMaterializer,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._get_content_stage_wrapper import (
    _GetContentStageWrapper,
)
from quickapp.orchestrator_attachment_strategies.lazy_on_demand._get_content_tool_response import (
    GetContentToolResponse,
)
from quickapp.shared.home_path.home_path_resolver import HomePathResolver

logger = logging.getLogger(__name__)

_UNSUPPORTED_REFERENCE_MESSAGE = (
    "Unsupported file reference. Pass a DIAL storage path ('files/...'), a skill file "
    "URL ('skills/<bucket>/<skill>/files/...'), a path "
    "relative to the agent's home dir (e.g. 'reports/img.png'), or an external "
    "http(s) URL."
)


class _ResolvedAttachment(BaseModel):
    """The fetchable DIAL ``url`` plus display ``mime``/``title`` for one attachment."""

    model_config = ConfigDict(frozen=True)

    url: str
    mime: str
    title: str
    needs_access_check: bool = False


@inject
class _GetContentTool(StagedBaseTool):

    def __init__(
        self,
        stage_wrapper_builder: AssistedBuilder[_GetContentStageWrapper],
        tool_config: InternalTool,
        perf_timer: PerformanceTimer,
        attachment_acceptance: _AttachmentAcceptance,
        messages_mixin: MessagesMixin,
        deferred_stage_close_registry: DeferredStageCloseRegistry,
        materializer: _AttachmentMaterializer,
        home_resolver: HomePathResolver,
        dial_file_service: DialFileService,
        project: PROJECT_CONTEXT,
        argument_transformers: list[ToolArgumentTransformer] | None = None,
        **kwargs: Any,
    ):
        super().__init__(
            stage_wrapper_builder=stage_wrapper_builder,  # type: ignore[arg-type]
            perf_timer=perf_timer,
            tool_config=tool_config,
            stage_display_level=StageDisplayLevel.INFO,
            deferred_stage_close_registry=deferred_stage_close_registry,
            argument_transformers=argument_transformers,
            **kwargs,
        )
        self.__messages_mixin: MessagesMixin = messages_mixin
        self.__attachment_acceptance: _AttachmentAcceptance = attachment_acceptance
        self.__stage_close_registry: DeferredStageCloseRegistry = deferred_stage_close_registry
        self.__materializer: _AttachmentMaterializer = materializer
        self.__home_resolver: HomePathResolver = home_resolver
        self.__dial_file_service: DialFileService = dial_file_service
        self.__project = project

    def _tool_error(self, message: str) -> ToolErrorException:
        """A tool error whose body tells the model what failed and which MIME types are accepted."""
        response = GetContentToolResponse.fail(
            message=message,
            accepted_types=list(
                self.__attachment_acceptance.advertised_input_attachment_types or []
            ),
        )
        return ToolErrorException(self._resolve_tool_name(), response.content_summary())

    async def _run_in_stage_async(
        self,
        stage_wrapper: BaseStageWrapper | None = None,
        tool_call_id: str | None = None,
        attachment_url: str | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> ToolCallResult:
        if attachment_url is None or not str(attachment_url).strip():
            logger.debug("get_content tool rejected: empty attachment_url")
            raise self._tool_error("Missing or empty attachment_url.")

        normalized_url = normalize_attachment_url_argument(str(attachment_url))
        try:
            resolved = await self._resolve_attachment(normalized_url)
            self._ensure_mime_accepted(resolved)
        except InvalidToolCallParameterException as exc:
            raise self._tool_error(str(exc)) from exc
        if resolved.needs_access_check:
            await self._ensure_readable(resolved.url, display_url=normalized_url)

        return self._build_result(
            stage_wrapper,
            tool_call_id,
            payload_url=normalized_url,
            resolved=resolved,
        )

    async def _resolve_attachment(self, normalized_url: str) -> _ResolvedAttachment:
        """Classify ``normalized_url``'s scheme and resolve it to a fetchable DIAL
        url plus display metadata. Raises ``InvalidToolCallParameterException`` for
        any unsupported or unresolvable reference."""
        if skill_root_of_file_url(normalized_url) is not None:
            # A skill file goes to the model by its own URL; Core checks access.
            return self._resolve_dial(normalized_url)
        scheme = self.__materializer.classify(normalized_url)
        if scheme == UrlScheme.EXTERNAL:
            # Promote to a durable DIAL file the deployment can fetch; the promoted url
            # rides only on the attachment, while the payload echoes the original url.
            try:
                return await self._resolve_external(normalized_url)
            except InvalidToolCallParameterException as exc:
                logger.debug("get_content tool rejected: external promotion failed (%s)", exc)
                raise
        if scheme == UrlScheme.DIAL_APPDIR_RELATIVE:
            # Agent-home-relative reference (the convention spoken by the file tools),
            # then handled as the full URL it resolves to; the payload echoes the
            # reference as passed.
            try:
                normalized_url = await self.__home_resolver.resolve_appdata_url(
                    normalized_url, parameter_name="attachment_url"
                )
            except InvalidToolCallParameterException as exc:
                logger.info("get_content tool rejected: home-relative resolution failed (%s)", exc)
                raise
            scheme = UrlScheme.DIAL
        if scheme == UrlScheme.DIAL:
            if not is_dial_storage_path(normalized_url):
                logger.debug("get_content tool rejected: URL is not a relative storage path")
                raise InvalidToolCallParameterException(
                    "attachment_url", _UNSUPPORTED_REFERENCE_MESSAGE
                )
            if normalized_url.startswith("projects/"):
                # Only the current project's files, as in the file tools and the attachment
                # resolver: Core's grant covers all of the user's projects.
                project_url = current_project_url(self.__project, normalized_url)
                if project_url is None:
                    logger.info("get_content tool rejected: not the current project's url")
                    raise InvalidToolCallParameterException(
                        "attachment_url", CURRENT_PROJECT_ONLY_MESSAGE
                    )
                return self._resolve_dial(project_url)
            return self._resolve_dial(normalized_url)
        logger.debug("get_content tool rejected: unsupported url scheme")
        raise InvalidToolCallParameterException("attachment_url", _UNSUPPORTED_REFERENCE_MESSAGE)

    def _ensure_mime_accepted(self, resolved: _ResolvedAttachment) -> None:
        """Raises ``InvalidToolCallParameterException`` when the orchestrator
        deployment does not accept ``resolved.mime``."""
        if self.__attachment_acceptance.accepts_mime_type(resolved.mime):
            return
        logger.debug(
            "get_content tool rejected: orchestrator does not accept MIME %s for deployment id=%s",
            resolved.mime,
            self.__attachment_acceptance.deployment_id,
        )
        raise InvalidToolCallParameterException(
            "attachment_url", "Orchestrator deployment does not accept this file type."
        )

    async def _ensure_readable(self, url: str, *, display_url: str) -> None:
        """Raises ``ToolErrorException`` unless the app can read the DIAL file ``url``."""
        try:
            await self.__dial_file_service.get_metadata(url)
        except DialException as exc:
            logger.info("get_content tool rejected: access check failed (%s)", exc.status_code)
            if exc.status_code == 403:
                message = f"Access denied: the app has no permission to read {display_url}"
            elif exc.status_code == 404:
                message = f"File not found: {display_url}"
            elif exc.status_code == 400:
                message = f"Invalid DIAL file URL: {display_url}"
            else:
                message = f"Could not check access to {display_url}. Try again"
            raise self._tool_error(message) from exc

    async def _resolve_external(self, normalized_url: str) -> _ResolvedAttachment:
        """Promote an external url to a durable DIAL file and resolve its display
        metadata. Raises ``InvalidToolCallParameterException`` if promotion is blocked.
        """
        promoted = await self.__materializer.materialize_external(normalized_url)
        attachment_file_url = normalize_attachment_url_argument(str(promoted.url))
        mime = promoted.type or inferred_mime_type_for_file_context_url(attachment_file_url)
        title = str(promoted.title) if promoted.title else attachment_file_url.rsplit("/", 1)[-1]
        return _ResolvedAttachment(url=attachment_file_url, mime=mime, title=title)

    def _resolve_dial(self, normalized_url: str) -> _ResolvedAttachment:
        """Resolve display metadata for a DIAL storage url. Honors an explicit
        type/title when the url matches a user attachment; otherwise infers from the
        filename. (A matching admin context carries no explicit type/title, so it
        yields the same inference as the fallback.)
        """
        canonical = canonical_url(normalized_url)
        matched = next(
            (
                att
                for att in user_attachments_from_messages(self.__messages_mixin.messages)
                if att.url
                and canonical_url(normalize_attachment_url_argument(str(att.url))) == canonical
            ),
            None,
        )
        if matched is not None:
            mime = attachment_mime_type(matched)
            title = str(matched.title) if matched.title else normalized_url.rsplit("/", 1)[-1]
        else:
            mime = inferred_mime_type_for_file_context_url(normalized_url)
            title = normalized_url.rsplit("/", 1)[-1]
        return _ResolvedAttachment(
            url=canonical,
            mime=mime,
            title=title,
            # Chat attachments are already shared with the app; Core has no per-file
            # metadata for project files, and skill files are not v1 files.
            needs_access_check=matched is None and normalized_url.startswith("files/"),
        )

    def _build_result(
        self,
        stage_wrapper: BaseStageWrapper | None,
        tool_call_id: str | None,
        *,
        payload_url: str,
        resolved: _ResolvedAttachment,
    ) -> ToolCallResult:
        attachment = Attachment(
            title=resolved.title,
            type=resolved.mime or "application/octet-stream",
            url=resolved.url,
        )
        response = GetContentToolResponse.success(
            display_url=payload_url,
            title=resolved.title,
            mime_type=str(attachment.type or ""),
        )
        content, state = response.tool_parts()
        result = ToolCallResult(
            content=content,
            content_type="text/plain",
            attachments=[attachment],
            state=state,
        )
        logger.debug(
            "get_content tool allowed: deployment_id=%s url_basename=%s type=%s",
            self.__attachment_acceptance.deployment_id,
            resolved.title,
            attachment.type,
        )
        if stage_wrapper:
            self._apply_to_stage(result, stage_wrapper, tool_call_id)
        return result

    def _apply_to_stage(
        self,
        result: ToolCallResult,
        stage_wrapper: BaseStageWrapper,
        tool_call_id: str | None,
    ) -> None:
        display = self._tool_config.display
        defer_close = bool(display and display.stage and display.stage.defer_close)
        if not defer_close:
            stage_wrapper.add_result(result)
            return

        def apply_success_to_stage() -> None:
            stage_wrapper.add_result(result)

        self.__stage_close_registry.register_stage_ui_before_close(
            stage_wrapper,
            apply_success_to_stage,
            tool_call_id=tool_call_id,
        )
