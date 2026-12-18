from aidial_sdk.chat_completion.request import StaticTool
from aidial_sdk.exceptions import InvalidRequestError
from fastapi_injector import request_scope
from injector import Binder, Module, NoScope, ProviderOf, multiprovider, provider, singleton
from openai.lib.azure import AsyncAzureOpenAI

from quickapp.common import (
    DIAL_API_KEY,
    DIAL_BEARER,
    EXTERNAL_TOOL_NAMES,
    ORCHESTRATOR_AZURE_CLIENT,
    ForwardedHeaders,
    StagedBaseTool,
)
from quickapp.common.abstract.base_prompt_provider import PromptPartProvider
from quickapp.common.abstract.base_transformer import MessagesTransformer, PreInvocationTransformer
from quickapp.common.abstract.chat_completion_recovery_policy import ChatCompletionRecoveryPolicy
from quickapp.common.abstract.completion_hook_runner import CompletionHookRunner
from quickapp.common.abstract.tool_attachment_keep_policy import AttachmentKeepPolicy
from quickapp.common.abstract.tool_call_result_enricher import ToolCallResultEnricher
from quickapp.common.abstract.tool_call_result_processor import ToolCallResultProcessor
from quickapp.common.abstract.tool_execution_history_policy import ToolExecutionHistoryPolicy
from quickapp.common.base_initializer import CompletionInitializer
from quickapp.common.chat_completion_recovery import ChatCompletionRecoveryService
from quickapp.common.chat_completion_stream.chat_stream_sink_factory import ChatStreamSinkFactory
from quickapp.common.chat_completion_stream.handler import ChatCompletionStreamHandler
from quickapp.common.deferred_tool_types import DeferredToolName
from quickapp.common.dial_settings import DialSettings
from quickapp.common.exceptions import InitializationException
from quickapp.common.model_hidden_tool import ModelHiddenTool
from quickapp.common.request_async_close_registry import RequestAsyncCloseRegistry
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.state_holder import StateHolder
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.config.agent_settings import AgentSettings
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT
from quickapp.config.tool_result_limit import ToolResultLimitSettings
from quickapp.config.tools.base import (
    BaseOpenAITool,
    ConfigurableSchemaArray,
    ConfigurableSchemaSimpleType,
    JsonSchemaSimpleType,
    JsonTypeEnum,
    OpenAiToolConfig,
    remove_const_schema_params,
    to_llm_tool_dict,
)
from quickapp.config.tools.deployment import DialDeploymentTool
from quickapp.config.tools.display.paramenter import (
    FormattedParameterConfig,
    ParameterDisplayConfig,
)
from quickapp.core.agent._attachment_filter import _AttachmentFilter
from quickapp.core.agent._chat_completion_config_builder import _ChatCompletionConfigBuilder
from quickapp.core.agent._dial_system_prompt_initializer import _DialSystemPromptInitializer
from quickapp.core.agent._form_value_content_transformer import _FormValueContentTransformer
from quickapp.core.agent._messages_transformers import _AddSystemPromptTransformer
from quickapp.core.agent._orchestrator_deployment_initializer import (
    _OrchestratorDeploymentInitializer,
    _OrchestratorStaticToolsContext,
)
from quickapp.core.agent._prompt_cache_breakpoints import _PromptCacheBreakpoints
from quickapp.core.agent._prompt_providers import ConfigBasedPromptProvider
from quickapp.core.agent._scrub_extra_fields_transformer import _ScrubExtraFieldsTransformer
from quickapp.core.agent._suppressed_attachment_registry import SuppressedAttachmentRegistry
from quickapp.core.agent._tool_choice_holder import _ToolChoiceHolder
from quickapp.core.agent._tool_result_size_limit_processor import ToolCallResultSizeLimitProcessor
from quickapp.core.agent.assistant_invoker import AssistantInvoker
from quickapp.core.agent.lazy_loaded_tools_holder import LazyLoadedToolsHolder
from quickapp.core.agent.models import OpenAiToolConfigDict
from quickapp.core.agent.orchestrator import Orchestrator
from quickapp.core.agent.orchestrator_capabilities import OrchestratorCapabilities
from quickapp.core.agent.orchestrator_deployment_cache_service import (
    OrchestratorDeploymentCacheService,
)
from quickapp.core.application._request_context import _RequestContext
from quickapp.dial_core_services.core_http_pool import CoreHttpPool

DEFAULT_QUERY_PARAM = ConfigurableSchemaSimpleType(
    type=JsonTypeEnum.string,
    description="Query prompt to the tool",
    display=ParameterDisplayConfig(
        stage=FormattedParameterConfig(show_value_in_stage_title=True, name="**Prompt:** ")
    ),
)

DEFAULT_ATTACHMENT_URLS_PARAM = ConfigurableSchemaArray(
    type=JsonTypeEnum.array,
    description="A list of full URLs for each attachment related to the tool call. Each item is a reference, never inline content: a DIAL file or resource path or an external `https://` URL. Personal file storage uses `files/bucket/foo.pdf`; composite resources include `projects/bucket/My%20Project/files/context/foo.pdf` and `skills/bucket/my-skill/files/reference.md`. These are examples, not a naming rule for all resources. Preserve the supplied resource path verbatim when adding `file:url::`; never change its root or prepend `files/`. Support for a resource type depends on the tool and receiving deployment. Inline forms (`file:data::`, `file:base64::`, `file:text::`, a literal `data:` URI) are not accepted and will be rejected. *Always provide a list*, even if there is only one attachment. Do not provide a single string; use a list with one element instead. If there are no attachments, provide an empty list.",
    items=JsonSchemaSimpleType(type=JsonTypeEnum.string),
    display=ParameterDisplayConfig(stage=FormattedParameterConfig(name="**Files:** ")),
)


class AgentModule(Module):

    def configure(self, binder: Binder) -> None:
        # FIXME: mypy warning:
        binder.bind(Orchestrator, to=Orchestrator)  # type: ignore[type-abstract]
        binder.bind(_ToolChoiceHolder, to=_ToolChoiceHolder, scope=request_scope)
        binder.bind(StateHolder, to=StateHolder, scope=request_scope)
        binder.bind(LazyLoadedToolsHolder, to=LazyLoadedToolsHolder, scope=request_scope)
        binder.bind(
            DeferredStageCloseRegistry,
            to=DeferredStageCloseRegistry,
            scope=request_scope,
        )
        binder.bind(
            RequestAsyncCloseRegistry,
            to=RequestAsyncCloseRegistry,
            scope=request_scope,
        )
        binder.bind(
            ChatCompletionRecoveryService,
            to=ChatCompletionRecoveryService,
            scope=request_scope,
        )
        binder.bind(AssistantInvoker, to=AssistantInvoker, scope=NoScope)
        binder.bind(_ChatCompletionConfigBuilder, to=_ChatCompletionConfigBuilder, scope=NoScope)
        binder.bind(_PromptCacheBreakpoints, to=_PromptCacheBreakpoints, scope=singleton)
        binder.bind(ChatStreamSinkFactory, to=ChatStreamSinkFactory, scope=NoScope)
        binder.bind(ChatCompletionStreamHandler, to=ChatCompletionStreamHandler, scope=NoScope)
        binder.bind(_AttachmentFilter, to=_AttachmentFilter, scope=request_scope)
        binder.bind(
            SuppressedAttachmentRegistry, to=SuppressedAttachmentRegistry, scope=request_scope
        )
        binder.bind(
            _AddSystemPromptTransformer, to=_AddSystemPromptTransformer, scope=request_scope
        )
        binder.bind(
            _ScrubExtraFieldsTransformer, to=_ScrubExtraFieldsTransformer, scope=request_scope
        )
        binder.bind(
            _FormValueContentTransformer, to=_FormValueContentTransformer, scope=request_scope
        )
        binder.bind(AgentSettings, to=AgentSettings, scope=singleton)
        binder.bind(ToolResultLimitSettings, to=ToolResultLimitSettings, scope=singleton)
        binder.bind(ToolCallResultSizeLimitProcessor, to=ToolCallResultSizeLimitProcessor)
        binder.bind(ConfigBasedPromptProvider, to=ConfigBasedPromptProvider, scope=request_scope)
        binder.bind(
            OrchestratorDeploymentCacheService,
            to=OrchestratorDeploymentCacheService,
            scope=singleton,
        )
        binder.bind(
            _OrchestratorDeploymentInitializer,
            to=_OrchestratorDeploymentInitializer,
            scope=request_scope,
        )
        binder.bind(
            _DialSystemPromptInitializer,
            to=_DialSystemPromptInitializer,
            scope=request_scope,
        )
        binder.bind(
            _OrchestratorStaticToolsContext,
            to=_OrchestratorStaticToolsContext,
            scope=request_scope,
        )

    @multiprovider
    def _provide_completion_initializers(
        self,
        initializer_provider: ProviderOf[_OrchestratorDeploymentInitializer],
        system_prompt_initializer_provider: ProviderOf[_DialSystemPromptInitializer],
    ) -> list[CompletionInitializer]:
        return [initializer_provider.get(), system_prompt_initializer_provider.get()]

    @multiprovider
    def _provide_initialization_exceptions(
        self, system_prompt_initializer: _DialSystemPromptInitializer
    ) -> list[InitializationException]:
        # Resolved by _InitializationErrorHandler after the initializers have run, so the
        # list already holds whatever initialize() recorded.
        return list(system_prompt_initializer.initialization_exceptions)

    @provider
    def provide_orchestrator_capabilities(
        self, initializer: _OrchestratorDeploymentInitializer
    ) -> OrchestratorCapabilities:
        return initializer.capabilities

    @provider
    def provide_openai_client(
        self,
        dial_settings: DialSettings,
        api_key: DIAL_API_KEY,
        orchestrator_deployment: ORCHESTRATOR_DEPLOYMENT,
        forwarded_headers: ForwardedHeaders,
        bearer: DIAL_BEARER,
        core_http_pool: CoreHttpPool,
    ) -> ORCHESTRATOR_AZURE_CLIENT:
        headers = dict(forwarded_headers or {})

        if bearer:
            headers["Authorization"] = f"Bearer {bearer.get_secret_value()}"

        azure_client = AsyncAzureOpenAI(
            azure_endpoint=dial_settings.url,
            api_key=api_key.get_secret_value(),
            azure_deployment=orchestrator_deployment.deployment_id,
            api_version=dial_settings.api_version,
            default_headers=headers,
            http_client=core_http_pool.openai_http_client(),
        )
        return azure_client

    @multiprovider
    def provide_openai_tools(
        self,
        tools: list[StagedBaseTool],
        static_tools: list[StaticTool],
        deferred_tool_names: list[DeferredToolName],
        allowlist: ToolAllowlist,
    ) -> list[OpenAiToolConfigDict]:
        deferred_names = frozenset(deferred_tool_names)
        openai_functions = []
        for tool in allowlist.filter_tools(tools):
            if isinstance(tool.tool_config, BaseOpenAITool):
                open_ai_tool: OpenAiToolConfig = tool.tool_config.open_ai_tool
                if open_ai_tool.function.name in deferred_names:
                    continue
                open_ai_tool = remove_const_schema_params(open_ai_tool)
                if isinstance(tool.tool_config, DialDeploymentTool):
                    open_ai_tool = self._append_default_props(open_ai_tool)
                open_ai_tool = tool.enrich_openai_tool_schema(open_ai_tool)
                openai_functions.append(to_llm_tool_dict(open_ai_tool))
        for default_tool in allowlist.filter_static(static_tools):
            openai_functions.append(default_tool.model_dump(mode="json", exclude_none=True))
        return openai_functions

    @multiprovider
    def provide_static_tools(
        self, orchestrator_static_tools_context: _OrchestratorStaticToolsContext
    ) -> list[StaticTool]:
        return orchestrator_static_tools_context.static_tools

    @multiprovider
    def provide_extra_openai_tools(
        self,
        context: _RequestContext,
        tools: list[StagedBaseTool],
        model_hidden_tools: list[ModelHiddenTool],
        static_tools: list[StaticTool],
    ) -> list[OpenAiToolConfigDict]:
        extra_tools = context.extra_tools
        if not extra_tools:
            return []
        # Model-hidden tools count too: external tools are routed by name, so a client tool sharing
        # a hidden tool's name would hijack the hook's synthetic tool-call pair in the history.
        server_names: set[str] = {
            tool.tool_config.open_ai_tool.function.name
            for tool in [*tools, *model_hidden_tools]
            if isinstance(tool.tool_config, BaseOpenAITool)
        } | {st.static_function.name for st in static_tools}
        for t in extra_tools:
            if t.function.name in server_names:
                raise InvalidRequestError(
                    message=f"Tool name '{t.function.name}' conflicts with a server-configured tool",
                    display_message=(
                        f"The tool name '{t.function.name}' conflicts with a server-configured tool."
                        " Use a different name."
                    ),
                )
        return [t.model_dump(mode="json", exclude_none=True) for t in extra_tools]

    @provider
    @request_scope
    def provide_tool_names(self, context: _RequestContext) -> EXTERNAL_TOOL_NAMES:
        return frozenset(
            t.function.name for t in context.extra_tools if t.function and t.function.name
        )

    @staticmethod
    def _append_default_props(converted_open_ai_tool: OpenAiToolConfig):
        if "query" not in converted_open_ai_tool.function.parameters.properties:
            converted_open_ai_tool.function.parameters.properties["query"] = DEFAULT_QUERY_PARAM
        if "attachment_urls" not in converted_open_ai_tool.function.parameters.properties:
            converted_open_ai_tool.function.parameters.properties["attachment_urls"] = (
                DEFAULT_ATTACHMENT_URLS_PARAM
            )
        return converted_open_ai_tool

    @multiprovider
    def provide_message_transformers(
        self,
        scrub_extra_fields: _ScrubExtraFieldsTransformer,
        form_value_content: _FormValueContentTransformer,
        add_system_prompt: _AddSystemPromptTransformer,
    ) -> list[MessagesTransformer]:
        return [
            form_value_content,
            scrub_extra_fields,
            add_system_prompt,
        ]

    @multiprovider
    def provide_pre_invocation_transformers(
        self,
        attachment_filter: _AttachmentFilter,
    ) -> list[PreInvocationTransformer]:
        return [attachment_filter]

    @multiprovider
    def provide_chat_completion_recovery_policies(self) -> list[ChatCompletionRecoveryPolicy]:
        return []

    @multiprovider
    def provide_tool_execution_history_policies(self) -> list[ToolExecutionHistoryPolicy]:
        return []

    @multiprovider
    def provide_model_hidden_tools(self) -> list[ModelHiddenTool]:
        return []

    @multiprovider
    def provide_completion_hook_runners(self) -> list[CompletionHookRunner]:
        return []

    @multiprovider
    def provide_tool_attachment_keep_policies(self) -> list[AttachmentKeepPolicy]:
        return []

    @multiprovider
    def provide_tool_call_result_enrichers(self) -> list[ToolCallResultEnricher]:
        return []

    @multiprovider
    def provide_tool_call_result_processors(
        self,
        size_limit_processor: ToolCallResultSizeLimitProcessor,
    ) -> list[ToolCallResultProcessor]:
        return [size_limit_processor]

    @multiprovider
    def provide_prompt_parts(
        self,
        config_prompt: ConfigBasedPromptProvider,
    ) -> list[PromptPartProvider]:
        return [config_prompt]
