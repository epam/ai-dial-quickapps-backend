from injector import ProviderOf, inject

from quickapp.agent_hooks._handlers import resolve_hook_tool_name
from quickapp.agent_hooks._hook_tool_registry import HookToolRegistry
from quickapp.common.base_initializer import PostMessagesInitializer
from quickapp.common.initialization_issue import InitializationIssue, InitializationIssueLevel
from quickapp.config.application import ApplicationConfig
from quickapp.config.hooks import ToolCallHookConfig


@inject
class _AgentHooksValidator(PostMessagesInitializer):
    """Reports tool-call hooks whose tool was not initialized. Runs after messages are set:
    the tool list includes message-dependent tools."""

    def __init__(
        self,
        app_config_provider: ProviderOf[ApplicationConfig],
        tool_registry: HookToolRegistry,
    ):
        self._app_config_provider = app_config_provider
        self._tool_registry = tool_registry

    async def initialize(self) -> list[InitializationIssue]:
        hooks = [
            config
            for config in self._app_config_provider.get().hooks or []
            if isinstance(config, ToolCallHookConfig)
        ]
        if not hooks:
            return []
        tool_names = {
            tool.tool_config.open_ai_tool.function.name for tool in self._tool_registry.tools
        }
        return [
            InitializationIssue(
                level=InitializationIssueLevel.ERROR,
                subject=tool_name,
                message=f"Hook tool '{tool_name}' not found in initialized tools",
            )
            for config in hooks
            if (tool_name := resolve_hook_tool_name(config)) not in tool_names
        ]
