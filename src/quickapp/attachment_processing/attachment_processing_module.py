import logging

from aidial_sdk.chat_completion import Message
from fastapi_injector import request_scope
from injector import AssistedBuilder, Binder, Module, multiprovider

from quickapp.attachment_processing._attachment_notification_injector import (
    _AttachmentNotificationInjector,
)
from quickapp.attachment_processing._available_context_tool import _AvailableContextTool
from quickapp.attachment_processing._context_entries import should_activate_context_tool
from quickapp.attachment_processing._expanded_context_file_urls import ExpandedContextFileUrls
from quickapp.attachment_processing._legacy_user_image_keep_policy import _LegacyUserImageKeepPolicy
from quickapp.attachment_processing._tool_configs import AVAILABLE_CONTEXT_TOOL_CONFIG
from quickapp.common import StagedBaseTool
from quickapp.common.abstract.base_transformer import MessagesTransformer
from quickapp.common.abstract.tool_attachment_keep_policy import AttachmentKeepPolicy
from quickapp.common.abstract.tool_result_trust_policy import (
    ToolResultTrustPolicy,
    TrustedToolNames,
)
from quickapp.common.tool_names import INTERNAL_ATTACHMENTS_AVAILABLE_CONTEXT_TOOL_NAME
from quickapp.config.application import ApplicationConfig

logger = logging.getLogger(__name__)


class AttachmentProcessingModule(Module):
    def configure(self, binder: Binder) -> None:
        binder.bind(ExpandedContextFileUrls, to=ExpandedContextFileUrls, scope=request_scope)
        binder.bind(_AvailableContextTool, to=_AvailableContextTool, scope=request_scope)
        binder.bind(
            _AttachmentNotificationInjector,
            to=_AttachmentNotificationInjector,
            scope=request_scope,
        )
        logger.debug("AttachmentProcessingModule module configuration completed")

    @multiprovider
    def _provide_internal_tools(
        self,
        app_config: ApplicationConfig,
        messages: list[Message],
        ac_builder: AssistedBuilder[_AvailableContextTool],
    ) -> list[StagedBaseTool]:
        tools: list[StagedBaseTool] = []
        if should_activate_context_tool(app_config.contexts, messages):
            tools.append(
                ac_builder.build(
                    tool_config=AVAILABLE_CONTEXT_TOOL_CONFIG,
                    name=AVAILABLE_CONTEXT_TOOL_CONFIG.open_ai_tool.function.name,
                    description=AVAILABLE_CONTEXT_TOOL_CONFIG.open_ai_tool.function.description,
                    contexts=list(app_config.contexts),
                )
            )
        return tools

    @multiprovider
    def provide_message_transformers(
        self,
        attachment_notification_injector: _AttachmentNotificationInjector,
    ) -> list[MessagesTransformer]:
        return [attachment_notification_injector]

    @multiprovider
    def provide_tool_result_trust_policies(self) -> list[ToolResultTrustPolicy]:
        # The context list is built by QuickApps from the request, not returned by a tool.
        return [TrustedToolNames(frozenset({INTERNAL_ATTACHMENTS_AVAILABLE_CONTEXT_TOOL_NAME}))]

    @multiprovider
    def provide_tool_attachment_keep_policies(
        self, app_config: ApplicationConfig
    ) -> list[AttachmentKeepPolicy]:
        # The legacy keep policy preserves USER ``image/*`` attachments verbatim, which
        # is the pre-strategy default. When any ``attachment_strategy`` is configured
        # (currently only ``lazy_on_demand``), that strategy owns USER attachment
        # handling end-to-end via its own keep policy + synthetic injection, so the
        # legacy policy is unwired to avoid duplicating image bytes.
        if app_config.orchestrator.attachment_strategy is not None:
            return []
        return [_LegacyUserImageKeepPolicy()]
