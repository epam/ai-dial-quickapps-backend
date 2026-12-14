import logging

from fastapi_injector import request_scope
from injector import AssistedBuilder, Binder, Module, multiprovider, provider

from quickapp.common import StagedBaseTool
from quickapp.common.abstract.base_prompt_provider import PromptPartProvider
from quickapp.common.abstract.base_transformer import PreInvocationTransformer
from quickapp.common.deferred_tool_types import DeferredToolCatalogEntry, DeferredToolsetSummary
from quickapp.config.application import ApplicationConfig
from quickapp.config.tool_discovery import (
    HierarchySearchStrategyConfig,
    WindowSearchStrategyConfig,
    proxy_execution_enabled,
)
from quickapp.tool_discovery._anonymous_agent import _AnonymousAgent
from quickapp.tool_discovery._discovered_tools_state_stripper import _DiscoveredToolsStateStripper
from quickapp.tool_discovery._execute_deferred_tool import _ExecuteDeferredTool
from quickapp.tool_discovery._tool_configs import (
    EXECUTE_DEFERRED_TOOL_CONFIG,
    TOOL_SEARCH_TOOL_CONFIG,
)
from quickapp.tool_discovery._tool_search_hint_prompt_provider import _ToolSearchHintPromptProvider
from quickapp.tool_discovery._tool_search_stage_wrapper import _ToolSearchStageWrapper
from quickapp.tool_discovery._tool_search_tool import _ToolSearchTool
from quickapp.tool_discovery.strategies import (
    HierarchyStrategy,
    PlainStrategy,
    ToolSearchStrategy,
    WindowStrategy,
)

logger = logging.getLogger(__name__)


class ToolDiscoveryModule(Module):

    def configure(self, binder: Binder) -> None:
        binder.bind(_AnonymousAgent, to=_AnonymousAgent, scope=request_scope)
        binder.bind(_ToolSearchTool, to=_ToolSearchTool, scope=request_scope)
        binder.bind(_ExecuteDeferredTool, to=_ExecuteDeferredTool, scope=request_scope)
        binder.bind(_ToolSearchStageWrapper, to=_ToolSearchStageWrapper)
        binder.bind(_DiscoveredToolsStateStripper, to=_DiscoveredToolsStateStripper)
        binder.bind(
            _ToolSearchHintPromptProvider, to=_ToolSearchHintPromptProvider, scope=request_scope
        )

    @staticmethod
    def _is_enabled(config: ApplicationConfig) -> bool:
        return bool(
            config.orchestrator.tool_discovery and config.orchestrator.tool_discovery.enabled
        )

    @multiprovider
    def _provide_pre_invocation_transformers(
        self, stripper: _DiscoveredToolsStateStripper
    ) -> list[PreInvocationTransformer]:
        return [stripper]

    @provider
    def _provide_search_strategy(
        self,
        config: ApplicationConfig,
        agent: _AnonymousAgent,
        catalog: list[DeferredToolCatalogEntry],
        toolset_summaries: list[DeferredToolsetSummary],
    ) -> ToolSearchStrategy:
        discovery = config.orchestrator.tool_discovery
        assert discovery is not None, "search strategy requested while tool_discovery is unset"
        strategy_config = discovery.strategy
        if isinstance(strategy_config, WindowSearchStrategyConfig):
            return WindowStrategy(agent, strategy_config, catalog)
        if isinstance(strategy_config, HierarchySearchStrategyConfig):
            return HierarchyStrategy(agent, strategy_config, catalog, toolset_summaries)
        return PlainStrategy(agent, strategy_config, catalog)

    @multiprovider
    def _provide_tool_search_tools(
        self,
        config: ApplicationConfig,
        tool_builder: AssistedBuilder[_ToolSearchTool],
        execute_builder: AssistedBuilder[_ExecuteDeferredTool],
    ) -> list[StagedBaseTool]:
        if not self._is_enabled(config):
            return []

        tools: list[StagedBaseTool] = [tool_builder.build(tool_config=TOOL_SEARCH_TOOL_CONFIG)]
        logger.debug("ToolDiscoveryModule: tool_search meta-tool registered")
        if proxy_execution_enabled(config.orchestrator.tool_discovery):
            tools.append(execute_builder.build(tool_config=EXECUTE_DEFERRED_TOOL_CONFIG))
            logger.debug("ToolDiscoveryModule: deferred tool proxy registered")
        return tools

    @multiprovider
    def _provide_prompt_parts(
        self,
        config: ApplicationConfig,
        tool_search_hint: _ToolSearchHintPromptProvider,
    ) -> list[PromptPartProvider]:
        if not self._is_enabled(config):
            return []
        return [tool_search_hint]
