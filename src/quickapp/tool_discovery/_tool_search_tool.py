import json
import logging
from typing import Any

from injector import AssistedBuilder, inject

from quickapp.common import StagedBaseTool, ToolCallResult
from quickapp.common.abstract.base_tool_argument_transformer import ToolArgumentTransformer
from quickapp.common.base_stage_wrapper import BaseStageWrapper
from quickapp.common.deferred_tool_types import (
    DeferredToolCatalogEntry,
    DeferredToolDefinition,
    DeferredToolsetSummary,
)
from quickapp.common.deployment_usage import DeploymentUsage, ModelUsage
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.config.application import ApplicationConfig, StageDisplayLevel
from quickapp.config.tool_discovery import proxy_execution_enabled
from quickapp.config.tools.base import OpenAiToolConfig, OpenAiToolConfigDict
from quickapp.config.tools.internal import InternalTool
from quickapp.core.agent.lazy_loaded_tools_holder import LazyLoadedToolsHolder
from quickapp.tool_discovery._tool_configs import PROXY_CALL_RULE
from quickapp.tool_discovery._tool_search_stage_wrapper import _ToolSearchStageWrapper
from quickapp.tool_discovery._toolset_summary_format import format_toolset_summaries
from quickapp.tool_discovery.strategies import ToolSearchStrategy

logger = logging.getLogger(__name__)


@inject
class _ToolSearchTool(StagedBaseTool):
    """Meta-tool that discovers deferred tools on demand by delegating to the configured search strategy."""

    def __init__(
        self,
        stage_wrapper_builder: AssistedBuilder[_ToolSearchStageWrapper],
        tool_config: InternalTool,
        perf_timer: PerformanceTimer,
        catalog: list[DeferredToolCatalogEntry],
        definitions: list[DeferredToolDefinition],
        toolset_summaries: list[DeferredToolsetSummary],
        lazy_holder: LazyLoadedToolsHolder,
        strategy: ToolSearchStrategy,
        config: ApplicationConfig,
        stage_display_level: StageDisplayLevel = StageDisplayLevel.INFO,
        argument_transformers: list[ToolArgumentTransformer] | None = None,
        **kwargs: Any,
    ):
        super().__init__(
            stage_wrapper_builder=stage_wrapper_builder,  # type: ignore[arg-type]
            tool_config=tool_config,
            perf_timer=perf_timer,
            stage_display_level=stage_display_level,
            argument_transformers=argument_transformers,
            **kwargs,
        )
        self.__catalog = catalog
        self.__toolset_summaries = toolset_summaries
        self.__definitions_by_name: dict[str, OpenAiToolConfigDict] = {
            definition.name: definition.definition for definition in definitions
        }
        self.__lazy_holder = lazy_holder
        self.__strategy = strategy
        self.__proxy_execution = proxy_execution_enabled(config.orchestrator.tool_discovery)

    def enrich_openai_tool_schema(self, open_ai_tool: OpenAiToolConfig) -> OpenAiToolConfig:
        if self.__proxy_execution:
            open_ai_tool.function.description += f"\n\nThe result lists the matching tools with their full schemas. {PROXY_CALL_RULE}"
        summaries = self.__toolset_summaries
        if not summaries:
            return open_ai_tool

        open_ai_tool.function.description = (
            open_ai_tool.function.description
            + "\n\nAdditional toolsets available for discovery:\n"
            + format_toolset_summaries(summaries)
        )
        return open_ai_tool

    async def _run_in_stage_async(
        self,
        stage_wrapper: BaseStageWrapper | None = None,
        tool_call_id: str | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> ToolCallResult:
        query: str = kwargs.get("query", "")
        catalog = self.__catalog

        if not catalog:
            result = ToolCallResult(
                content="No additional tools are available for discovery.",
                content_type="text/plain",
            )
            if stage_wrapper:
                stage_wrapper.add_result(result)
            return result

        routing = await self.__strategy.search(query)
        if isinstance(stage_wrapper, _ToolSearchStageWrapper):
            stage_wrapper.add_warnings(routing.warnings)

        if routing.failures and not routing.names:
            result = ToolCallResult(
                content=(
                    "Tool search failed: "
                    + " ".join(routing.failures)
                    + " Tool discovery is unavailable; do not call this tool again."
                ),
                content_type="text/plain",
                usage=self.__routing_usage(routing.usage),
                is_error=True,
            )
            if stage_wrapper:
                stage_wrapper.add_result(result)
            return result

        discovered, definitions = self.__resolve(routing.names)
        if isinstance(stage_wrapper, _ToolSearchStageWrapper):
            stage_wrapper.set_discovered(discovered)
        if definitions and not self.__proxy_execution:
            self.__lazy_holder.add(definitions)

        content, content_type = self.__render(discovered, definitions)
        result = ToolCallResult(
            content=content, content_type=content_type, usage=self.__routing_usage(routing.usage)
        )
        if stage_wrapper:
            stage_wrapper.add_result(result)
        return result

    def __resolve(self, names: list[str]) -> tuple[list[str], list[OpenAiToolConfigDict]]:
        """The routed names that are in the catalog, with their tool definitions."""
        discovered: list[str] = []
        definitions: list[OpenAiToolConfigDict] = []
        for name in names:
            definition = self.__definitions_by_name.get(name)
            if definition is None:
                logger.warning("tool_search matched unknown tool name %r — skipping", name)
                continue
            discovered.append(name)
            definitions.append(definition)
        return discovered, definitions

    def __render(
        self, discovered: list[str], definitions: list[OpenAiToolConfigDict]
    ) -> tuple[str, str]:
        """The tool result: names, or with `proxy_execution` the schemas the model calls from."""
        if not discovered:
            return "No matching tools found for the given query.", "text/plain"
        if self.__proxy_execution:
            schemas = [definition.get("function", definition) for definition in definitions]
            return json.dumps(schemas, ensure_ascii=False), "application/json"
        return json.dumps(discovered, ensure_ascii=False), "application/json"

    def __routing_usage(self, usage: ModelUsage | None) -> list[DeploymentUsage] | None:
        if usage is None:
            return None
        return [
            DeploymentUsage(
                model_name=usage.model,
                deployment_name=self._resolve_tool_name(),
                deployment_id=usage.model,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
            )
        ]
