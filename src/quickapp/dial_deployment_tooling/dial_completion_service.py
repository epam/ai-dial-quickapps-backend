import logging
from collections.abc import AsyncIterable
from typing import Any

from aidial_client.types.chat.request_param import (
    AssistantMessageParam,
    CustomContentParam,
    SystemMessageParam,
    UserMessageParam,
)
from aidial_sdk.chat_completion import Choice, Stage
from injector import inject
from openai.types.chat import ChatCompletionChunk

from quickapp.common import DEPLOYMENT_AZURE_CLIENT, ForwardedHeaders, ToolCallResult
from quickapp.common.background_execution import notify_background_first_chunk
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.chat_completion_stream.exceptions import ChatStreamHandlerError
from quickapp.common.chat_completion_stream.handler import (
    ChatCompletionStreamHandler,
    ChatStreamConfig,
)
from quickapp.common.chat_completion_stream.stream_result import ChatStreamAccumulator
from quickapp.common.deployment_usage import DeploymentUsage
from quickapp.common.dial_request_fields import EXTRA_BODY
from quickapp.common.perf_timer.tool_milestones import mark_tool_milestone
from quickapp.common.presentation_settings import PresentationSettings
from quickapp.common.tool_timeout_utils import translate_timeout
from quickapp.dial_deployment_tooling._attachment_resolver import AttachmentResolver
from quickapp.dial_deployment_tooling.constants import (
    ATTACHMENT_PARAM,
    CONTENT_PARAM,
    EXTRA_HEADERS,
)
from quickapp.shared.config_resolvers.tool_timeout_resolver import ToolTimeoutResolver

logger = logging.getLogger(__name__)


def _mark_first_chunk() -> None:
    mark_tool_milestone("dial_first_chunk")
    notify_background_first_chunk()


@inject
class DialCompletionService:

    def __init__(
        self,
        azure_client: DEPLOYMENT_AZURE_CLIENT,
        forwarded_headers: ForwardedHeaders,
        stream_handler: ChatCompletionStreamHandler,
        timeout_resolver: ToolTimeoutResolver,
        attachment_resolver: AttachmentResolver,
        choice: Choice,
        presentation_settings: PresentationSettings,
    ) -> None:
        self.__azure_client = azure_client
        self.__forwarded_headers: ForwardedHeaders = forwarded_headers
        self.__stream_handler = stream_handler
        self.__timeout_resolver: ToolTimeoutResolver = timeout_resolver
        self.__attachment_resolver = attachment_resolver
        self.__choice = choice
        self.__include_usage: bool = presentation_settings.show_usage_statistics

    async def complete_request_async(
        self,
        params: dict[str, Any],
        deployment_id: str,
        deployment_name: str,
        stage_wrapper: BaseStageWrapper | None,
        relative_attachment_urls: list[str] | None = None,
        history: list[UserMessageParam | AssistantMessageParam] | None = None,
        supports_url_attachments: bool = False,
        parent_stage: Stage | None = None,
        system_prompt: str | None = None,
        form_value: Any | None = None,
    ) -> ToolCallResult:
        # Expect params to be pre-processed by BaseDeploymentTool._pre_process_params
        content = params.get(CONTENT_PARAM, "")
        if not content:
            # Treated as normal (at most a config smell), so DEBUG rather than WARNING.
            logger.debug(
                "Tool call content is empty. Check the tool configuration,"
                " it should use `query` parameter"
            )

        timeout = self.__timeout_resolver.resolve()
        async with translate_timeout(deployment_name, timeout):
            messages = await self.__build_request_messages(
                content,
                relative_attachment_urls,
                history,
                supports_url_attachments,
                system_prompt,
                form_value,
            )
            chat_params = self._build_chat_completion_params(
                params, deployment_id, messages, self.__forwarded_headers, self.__include_usage
            )
            mark_tool_milestone("dial_request_built")
            chunks = await self.__azure_client.chat.completions.create(**chat_params)
            mark_tool_milestone("dial_response_started")
            result = await self._consume_stream(chunks, stage_wrapper, parent_stage)
            mark_tool_milestone("dial_stream_completed")

        return ToolCallResult(
            content=result.content,
            content_type="text/markdown",
            # check if result.attachments: would return false for empty array
            attachments=result.attachments_or_none,
            annotations=result.annotations,
            form_schema=result.form_schema,
            state=result.state,
            usage=self.__get_deployment_usage(result, deployment_id, deployment_name),
        )

    @staticmethod
    def _build_chat_completion_params(
        params: dict[str, Any],
        deployment_id: str,
        messages: list[SystemMessageParam | UserMessageParam | AssistantMessageParam],
        forwarded_headers: ForwardedHeaders,
        include_usage: bool,
    ) -> dict[str, Any]:
        chat_completion_params: dict[str, Any] = {
            "model": deployment_id,
            "stream": True,
            "messages": messages,
        }
        if include_usage:
            chat_completion_params["stream_options"] = {"include_usage": True}

        # query and attachment_urls are used only for messages; all other params go in extra_body
        extra_body: dict[str, Any] = dict(params.get(EXTRA_BODY) or {})
        for k, v in params.items():
            if k in (CONTENT_PARAM, ATTACHMENT_PARAM, EXTRA_BODY):
                continue
            if v is None or v == {}:
                continue
            extra_body[k] = v
        if extra_body:
            chat_completion_params[EXTRA_BODY] = extra_body

        if forwarded_headers:
            chat_completion_params[EXTRA_HEADERS] = forwarded_headers

        return chat_completion_params

    async def _consume_stream(
        self,
        chunks: AsyncIterable[ChatCompletionChunk],
        stage_wrapper: BaseStageWrapper | None,
        parent_stage: Stage | None = None,
    ) -> ChatStreamAccumulator:
        if parent_stage is not None:
            config = ChatStreamConfig(
                stage_wrapper=stage_wrapper,
                destination=self.__choice,
                propagate_stages=True,
                stream_content=False,
                parent_stage=parent_stage,
                on_first_chunk=_mark_first_chunk,
            )
        else:
            config = ChatStreamConfig(stage_wrapper=stage_wrapper, on_first_chunk=_mark_first_chunk)
        try:
            return await self.__stream_handler.process_stream(
                chunks=chunks,
                config=config,
            )
        except ChatStreamHandlerError:
            logger.exception("Deployment stream handling failed.")
            raise

    @staticmethod
    def __get_deployment_usage(
        result: ChatStreamAccumulator,
        deployment_id: str,
        deployment_name: str,
    ) -> list[DeploymentUsage] | None:
        # A per-model breakdown (a nested QuickApp reports the models it used) supersedes the
        # deployment's own total, which would otherwise be counted twice.
        if result.usage_per_model:
            return [
                DeploymentUsage(
                    model_name=model_usage.model,
                    deployment_name=deployment_name,
                    deployment_id=model_usage.model,
                    prompt_tokens=model_usage.prompt_tokens,
                    completion_tokens=model_usage.completion_tokens,
                )
                for model_usage in result.usage_per_model
            ]
        if result.usage:
            return [
                DeploymentUsage(
                    model_name=deployment_id,
                    deployment_name=deployment_name,
                    deployment_id=deployment_id,
                    prompt_tokens=result.usage.prompt_tokens,
                    completion_tokens=result.usage.completion_tokens,
                )
            ]
        return None

    async def __build_request_messages(
        self,
        content: str,
        relative_attachment_urls: list[str] | None = None,
        history: list[UserMessageParam | AssistantMessageParam] | None = None,
        supports_url_attachments: bool = False,
        system_prompt: str | None = None,
        form_value: Any | None = None,
    ) -> list[SystemMessageParam | UserMessageParam | AssistantMessageParam]:
        messages: list[SystemMessageParam | UserMessageParam | AssistantMessageParam] = []
        if system_prompt:
            messages.append(SystemMessageParam(role="system", content=system_prompt))
        if history:
            messages.extend(history)
        messages.append(
            await self.__user_message_from_content_and_attachments(
                content, relative_attachment_urls, supports_url_attachments, form_value
            )
        )
        return messages

    async def __user_message_from_content_and_attachments(
        self,
        content,
        relative_attachment_urls: list[str] | None = None,
        supports_url_attachments: bool = False,
        form_value: Any | None = None,
    ) -> UserMessageParam:
        message = UserMessageParam(role="user", content=content)
        attachments = await self.__attachment_resolver.resolve_attachment_urls(
            relative_attachment_urls,
            supports_url_attachments=supports_url_attachments,
        )
        cc: CustomContentParam | None = None
        if attachments and len(attachments) > 0:
            cc = CustomContentParam(attachments=attachments)
        if form_value is not None:
            if cc is None:
                cc = CustomContentParam()
            cc["form_value"] = form_value
        if cc is not None:
            message["custom_content"] = cc
        return message
