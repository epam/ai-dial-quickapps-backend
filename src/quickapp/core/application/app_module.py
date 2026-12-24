from aidial_client import AsyncDial
from aidial_sdk.chat_completion import ChatCompletion, Choice, Message, Stage
from fastapi import FastAPI
from fastapi_injector import request_scope
from injector import Binder, Module, multiprovider, provider, singleton

from quickapp.common import (
    ACCEPT_LANGUAGE,
    CLIENT_CHANNEL_ID,
    DIAL_API_KEY,
    DIAL_BEARER,
    REASONING_EFFORT,
    REQUEST_MESSAGES,
    RESPONSE_FORMAT,
    TIMEZONE_HEADER_VALUE,
    TOOL_CHOICE,
    ForwardedHeaders,
)
from quickapp.common.abstract.completion_runner import BaseCompletionRunner
from quickapp.common.abstract.response_recovery import ResponseRecovery
from quickapp.common.dial_settings import DialSettings
from quickapp.common.feature_settings import FeatureSettings
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.common.presentation_settings import PresentationSettings
from quickapp.common.project_context import PROJECT_CONTEXT
from quickapp.common.tool_allowlist import ToolAllowlist
from quickapp.common.tool_timeout_utils import build_async_dial_timeout
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT, ApplicationConfig
from quickapp.config.predefined_content_provider import (
    PredefinedContentProvider,
    PredefinedSettings,
)
from quickapp.core.application._completion_runner import CompletionRunner
from quickapp.core.application._initialization_error_handler import _InitializationErrorHandler
from quickapp.core.application._messages_setup import _MessagesSetup
from quickapp.core.application._otel_settings import _OtelSettings
from quickapp.core.application._proxy_settings import ProxySettings
from quickapp.core.application._quick_app_application import _QuickAppApplication
from quickapp.core.application._quick_app_completion import _QuickAppCompletion
from quickapp.core.application._request_context import _RequestContext
from quickapp.core.application._request_context_setup import _RequestContextSetup
from quickapp.dial_core_services.recovering_http_client import recovering_dial_http_client
from quickapp.shared.config_resolvers.tool_timeout_resolver import ToolTimeoutResolver
from quickapp.shared.core_http_pool import CoreHttpPool


class AppModule(Module):
    """
    Dependency injection module configuring the application's core and agent infrastructure.

    Sets up FastAPI integration, chat completion handler, DIAL URL, API version, and request-scoped
    dependencies using the `injector` library. Provides per-request data (API key, config, choice, stage,
    and dial client) to other components. Supports initialization and agent infrastructure by
    wiring up request context and enabling extensible agent and initializer interfaces for
    modular application structure.
    """

    def configure(self, binder: Binder) -> None:
        binder.bind(FastAPI, to=_QuickAppApplication, scope=singleton)
        binder.bind(ChatCompletion, to=_QuickAppCompletion, scope=singleton)  # type: ignore[type-abstract]
        binder.bind(DialSettings, to=DialSettings, scope=singleton)
        binder.bind(ProxySettings, to=ProxySettings, scope=singleton)
        binder.bind(FeatureSettings, to=FeatureSettings, scope=singleton)
        binder.bind(_OtelSettings, to=_OtelSettings, scope=singleton)
        binder.bind(_RequestContext, to=_RequestContext, scope=request_scope)
        binder.bind(_RequestContextSetup, to=_RequestContextSetup, scope=request_scope)
        binder.bind(CompletionRunner, to=CompletionRunner, scope=request_scope)
        binder.bind(_MessagesSetup, to=_MessagesSetup, scope=request_scope)
        binder.bind(PresentationSettings, to=PresentationSettings, scope=singleton)
        binder.bind(PredefinedSettings, to=PredefinedSettings, scope=singleton)
        binder.bind(PredefinedContentProvider, to=PredefinedContentProvider, scope=singleton)
        binder.bind(PerformanceTimer, to=PerformanceTimer, scope=request_scope)
        binder.bind(
            _InitializationErrorHandler, to=_InitializationErrorHandler, scope=request_scope
        )

    @provider
    def __provide_base_completion_runner(self, runner: CompletionRunner) -> BaseCompletionRunner:
        return runner

    @provider
    def __provide_tool_allowlist(self, context: _RequestContext) -> ToolAllowlist:
        return context.tool_allowlist

    @provider
    def __provide_bearer(self, context: _RequestContext) -> DIAL_BEARER:
        return context.bearer

    @provider
    def __provide_api_key(self, context: _RequestContext) -> DIAL_API_KEY:
        return context.api_key

    @provider
    def __provide_application_config(self, context: _RequestContext) -> ApplicationConfig:
        return context.application_config

    @provider
    def __provide_choice(self, context: _RequestContext) -> Choice:
        return context.choice

    @provider
    def __provide_response_format(self, context: _RequestContext) -> RESPONSE_FORMAT:
        return context.response_format

    @multiprovider
    def __provide_request_messages(self, context: _RequestContext) -> REQUEST_MESSAGES:
        return context.request_messages

    @provider
    def __provide_tool_choice(self, context: _RequestContext) -> TOOL_CHOICE:
        return context.tool_choice

    @provider
    def __provide_reasoning_effort(self, context: _RequestContext) -> REASONING_EFFORT:
        return context.reasoning_effort

    @provider
    def __provide_forwarded_headers(self, context: _RequestContext) -> ForwardedHeaders:
        return context.forwarded_headers

    @provider
    def __provide_client_channel_id(self, context: _RequestContext) -> CLIENT_CHANNEL_ID:
        return context.client_channel_id

    @provider
    def __provide_project_context(self, context: _RequestContext) -> PROJECT_CONTEXT:
        return context.project_context

    @provider
    def __provide_accept_language(self, context: _RequestContext) -> ACCEPT_LANGUAGE:
        return context.accept_language

    @provider
    def __provide_timezone_header_value(self, context: _RequestContext) -> TIMEZONE_HEADER_VALUE:
        return context.timezone_header_value

    @provider
    def __provide_orchestrator_deployment(
        self, context: _RequestContext
    ) -> ORCHESTRATOR_DEPLOYMENT:
        return context.orchestrator_deployment

    @provider
    def __provide_stage(self, choice: Choice) -> Stage:
        return choice.create_stage()

    @provider
    @request_scope
    def __provide_async_dial(
        self,
        dial_settings: DialSettings,
        api_key: DIAL_API_KEY,
        bearer: DIAL_BEARER,
        timeout_resolver: ToolTimeoutResolver,
        recoveries: list[ResponseRecovery],
        core_http_pool: CoreHttpPool,
    ) -> AsyncDial:
        api_key_value = api_key.get_secret_value()
        bearer_value = bearer.get_secret_value() if bearer else None
        timeout = build_async_dial_timeout(timeout_resolver.resolve())
        return AsyncDial(
            base_url=dial_settings.url,
            api_key=api_key_value,
            api_version=dial_settings.api_version,
            bearer_token=bearer_value,
            timeout=timeout,
            http_client=recovering_dial_http_client(
                base_url=dial_settings.url,
                api_key=api_key_value,
                bearer_token=bearer_value,
                timeout=timeout,
                recoveries=recoveries,
                transport=core_http_pool.transport,
            ),
        )

    @provider
    def __provide_message_context(self, context: _RequestContext) -> MessagesMixin:
        return context

    @multiprovider
    def __provide_messages(self, context: _RequestContext) -> list[Message]:
        return context.messages
