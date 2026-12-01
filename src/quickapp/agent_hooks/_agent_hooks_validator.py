from injector import ProviderOf, inject

from quickapp.agent_hooks._handlers import resolve_hook_tool_name
from quickapp.agent_hooks._hook_tool_registry import HookToolRegistry
from quickapp.common.base_initializer import CompletionInitializer
from quickapp.common.initialization_issue import InitializationIssue
from quickapp.config.application import ApplicationConfig
from quickapp.config.hooks import ToolCallHookConfig


@inject
class _AgentHooksValidator(CompletionInitializer):
    """Reports tool-call hooks whose tool was not initialized."""

    # After every tool initializer (order 0).
    order = 100

    def __init__(
        self,
        app_config_provider: ProviderOf[ApplicationConfig],
        tool_registry: HookToolRegistry,
    ):
        self._app_config_provider = app_config_provider
        self._tool_registry = tool_registry

    async def initialize(self) -> list[InitializationIssue]:
        tool_names = {
            tool.tool_config.open_ai_tool.function.name for tool in self._tool_registry.tools
        }
        return [
            InitializationIssue.hook_tool_missing(tool_name)
            for config in self._app_config_provider.get().hooks or []
            if isinstance(config, ToolCallHookConfig)
            and (tool_name := resolve_hook_tool_name(config)) not in tool_names
        ]
